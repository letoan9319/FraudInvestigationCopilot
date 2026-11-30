import json
import logging
import os
import secrets
import sqlite3
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, URLSafeTimedSerializer
from neo4j.exceptions import DriverError, Neo4jError
from starlette.exceptions import HTTPException

from .ai.budget import Budget, QuotaExceeded
from .ai.explanation import explain
from .ai.planner import Clarify, check_scope, resolve
from .ai.providers import PlannerProvider, ProviderError
from .ai.providers.deepseek import DeepSeekProvider
from .ai.providers.gemini import GeminiProvider
from .contracts import (
    Ask,
    CaseView,
    Empty,
    Error,
    ExplainRequest,
    Explanation,
    GNNRanking,
    Health,
    Investigation,
    Plan,
    Report,
    ReportRequest,
    StartSimulation,
    Workspace,
)
from .demo.state import Session, Timeline
from .graph.analysis import execute, summary
from .graph.business_scope import linked_payouts
from .graph.neo4j_store import load_neo4j_seed
from .graph.ranking import load_ranking
from .graph.store import Case, load_seed
from .reports.markdown import render

ROOT = Path(__file__).resolve().parents[3]
COOKIE = "fraud_demo"
TTL = 7200
PREFIX = "/api/v1"

api_logger = logging.getLogger("fraud_copilot.api")
_UNSET = object()


def _first_header_hop(value: str | None) -> str:
    if not value:
        return ""
    return value.split(",")[0].strip()


def _expected_origin(request: Request) -> tuple[str, str]:
    trust_proxy = os.getenv("TRUST_PROXY_HEADERS", "true").strip().lower() == "true"
    if trust_proxy:
        proto = _first_header_hop(request.headers.get("x-forwarded-proto")) or request.url.scheme
        host = (
            _first_header_hop(request.headers.get("x-forwarded-host"))
            or _first_header_hop(request.headers.get("host"))
            or request.url.netloc
        )
        return proto.lower(), host.lower()
    return request.url.scheme.lower(), request.url.netloc.lower()


def create_app(
    dataset: Path | None = None,
    clock: Callable[[], float] = time.time,
    gemini: PlannerProvider | None | object = _UNSET,
    deepseek: PlannerProvider | None | object = _UNSET,
    budget: Budget | None = None,
) -> FastAPI:
    path = dataset or ROOT / "data/demo.sqlite"
    backend = "sqlite" if dataset is not None else os.getenv("GRAPH_BACKEND", "sqlite")
    if backend not in {"sqlite", "neo4j"}:
        raise ValueError("GRAPH_BACKEND must be sqlite or neo4j")
    static = ROOT / "apps/web/dist"
    secure = os.getenv("COOKIE_SECURE", "false").lower() == "true"
    secret = os.getenv("SESSION_SECRET")
    if secure and not secret:
        raise ValueError("SESSION_SECRET is required for HTTPS deployments")
    signer = URLSafeTimedSerializer(secret or secrets.token_hex(32), salt="demo-analyst-v1")
    seed: dict[str, Case] = {}
    version = "unavailable"
    gnn_ranking: GNNRanking | None = None
    timeline = Timeline(ROOT / "data/sim_timeline.json")

    gemini_provider: PlannerProvider | None = (
        GeminiProvider.from_env() if gemini is _UNSET else gemini  # type: ignore[assignment]
    )
    deepseek_provider: PlannerProvider | None = (
        DeepSeekProvider.from_env() if deepseek is _UNSET else deepseek  # type: ignore[assignment]
    )
    ai_budget = budget if budget is not None else Budget()
    gemini_active = gemini_provider is not None and bool(getattr(gemini_provider, "configured", True))
    deepseek_active = deepseek_provider is not None and bool(getattr(deepseek_provider, "configured", True))
    explanation_provider = deepseek_provider if isinstance(deepseek_provider, DeepSeekProvider) else None
    ai_mode: Literal["live", "template"] = "live" if (gemini_active or deepseek_active) else "template"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal version, seed, gnn_ranking
        try:
            version, seed = load_neo4j_seed() if backend == "neo4j" else load_seed(path)
        except (DriverError, Neo4jError, sqlite3.Error, OSError, ValueError, TypeError, IndexError, KeyError) as exc:
            api_logger.error("Graph snapshot could not load from %s (%s)", backend, type(exc).__name__)
            version, seed = "unavailable", {}
        gnn_ranking = None
        score_path = os.getenv("GNN_SCORES_PATH")
        if backend == "neo4j" and seed and score_path:
            try:
                alerts = [case for case in seed.values() if case.origin == "seed"]
                gnn_ranking = load_ranking(
                    Path(score_path), version, {case.id for case in alerts},
                    business_alert_ids={case.id for case in alerts if linked_payouts(case)},
                )
            except (OSError, ValueError) as exc:
                api_logger.warning("GNN ranking disabled (%s)", type(exc).__name__)
        yield

    app = FastAPI(
        title="Fraud Investigation Copilot",
        version="0.1.0",
        lifespan=lifespan,
        responses={code: {"model": Error} for code in [401, 403, 404, 409, 413, 415, 422, 429, 503]},
    )

    def fail(
        request: Request,
        status: int,
        code: str,
        message: str,
        suggestions: list[str] | None = None,
    ) -> JSONResponse:
        payload = Error(
            code=code,
            message=message,
            request_id=request.state.request_id,
            suggestions=list(suggestions or []),
        )
        return JSONResponse(
            payload.model_dump(),
            status_code=status,
            headers={"Cache-Control": "no-store", "X-Request-ID": request.state.request_id},
        )

    def log_api_request(request: Request, status_code: int, started: float) -> None:
        if not request.url.path.startswith(PREFIX):
            return
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        record = {
            "request_id": request.state.request_id,
            "method": request.method,
            "path": request.url.path,
            "status": status_code,
            "latency_ms": latency_ms,
            "plan_source": getattr(request.state, "plan_source", None),
        }
        api_logger.info(json.dumps(record, ensure_ascii=False))

    @app.middleware("http")
    async def envelope(request: Request, call_next):
        started = time.perf_counter()
        request.state.request_id = uuid4().hex
        request.state.plan_source = None
        res: Response | None = None
        if request.url.path.startswith(PREFIX) and request.method == "POST":
            origin = request.headers.get("origin")
            if origin:
                parsed = urlsplit(origin)
                if (parsed.scheme.lower(), parsed.netloc.lower()) != _expected_origin(request):
                    res = fail(request, 403, "origin", "Nguồn yêu cầu không khớp.")
            if res is None:
                size = request.headers.get("content-length", "")
                if not size.isdigit() or int(size) > 8192 or "transfer-encoding" in request.headers:
                    res = fail(
                        request,
                        413,
                        "body_size",
                        "Yêu cầu JSON phải có kích thước xác định, tối đa 8 KB.",
                    )
            if res is None:
                content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
                if content_type != "application/json":
                    res = fail(request, 415, "content_type", "Yêu cầu nội dung JSON.")
        if res is None:
            res = await call_next(request)
        res.headers["X-Request-ID"] = request.state.request_id
        if request.url.path.startswith(PREFIX):
            res.headers["Cache-Control"] = "no-store"
        elif request.url.path in ("/", "/index.html") and res.status_code in (200, 304):
            res.headers["Cache-Control"] = "no-cache"
        log_api_request(request, res.status_code, started)
        return res

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return fail(request, exc.status_code, f"http_{exc.status_code}", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return fail(request, 422, "invalid_request", "Kiểm tra trường nhập, kiểu dữ liệu và phạm vi giá trị.")

    @app.exception_handler(Clarify)
    async def clarify(request: Request, exc: Clarify):
        return fail(request, 422, "clarify", str(exc), suggestions=exc.suggestions)

    @app.exception_handler(QuotaExceeded)
    async def quota_exceeded(request: Request, exc: QuotaExceeded):
        return fail(request, 429, "ai_quota_exceeded", str(exc), suggestions=exc.suggestions)

    def session(request: Request, create: bool = False) -> Session:
        if "A01" not in seed:
            raise HTTPException(503, "Chưa nạp được bộ dữ liệu.")
        token = request.cookies.get(COOKIE)
        if token:
            try:
                return Session(**signer.loads(token, max_age=TTL))
            except (BadSignature, TypeError):
                pass
        if create:
            return Session.create()
        raise HTTPException(401, "Phiên đã hết hạn. Vui lòng vào lại bản demo.")

    def save(response: Response, state: Session):
        response.set_cookie(
            COOKIE,
            signer.dumps(asdict(state)),
            httponly=True,
            secure=secure,
            samesite="lax",
            max_age=TTL,
            path=PREFIX,
        )

    def snapshot(state: Session):
        return timeline.snapshot(state, clock(), version, seed["A01"].as_of)

    def workspace(state: Session) -> Workspace:
        rev, phase, run, live = snapshot(state)
        alerts = [summary(case) for case in seed.values() if case.origin == "seed"]
        controls = [summary(case) for case in seed.values() if case.origin == "control"]
        preview = None
        if live:
            result = execute(live, Plan(intent="case_summary", root_account_id=live.root), rev)
            preview = result.graph
            if result.alert.severity == "HIGH":
                alerts.insert(0, result.alert)
        return Workspace(
            snapshot_revision=rev,
            alerts=alerts,
            controls=controls,
            ai_mode=ai_mode,
            can_explain=deepseek_active and explanation_provider is not None,
            phase=phase,
            run_id=run,
            default_alert_id="A01",
            simulation_preview=preview,
            gnn_ranking=gnn_ranking if phase == "idle" else None,
        )

    def scoped(request: Request, cid: str, requested_rev: str, state: Session | None = None) -> Case:
        active_state = state if state is not None else session(request)
        rev, _, _, live = snapshot(active_state)
        if rev != requested_rev:
            raise HTTPException(409, "Dữ liệu phiên đã đổi. Vui lòng tải lại hồ sơ.")
        if live and live.id == cid and summary(live).severity == "HIGH":
            return live
        if cid not in seed:
            raise HTTPException(404, "Hồ sơ nằm ngoài phiên hiện tại.")
        return seed[cid]

    @app.get("/healthz", response_model=Health, responses={503: {"model": Health}})
    def health(response: Response):
        ready = "A01" in seed and (static / "index.html").is_file()
        response.status_code = 200 if ready else 503
        return Health(ready=ready, build=os.getenv("BUILD_ID", "local"), dataset_version=version)

    @app.post(PREFIX + "/session", response_model=Workspace)
    def enter(request: Request, response: Response, body: Empty):
        state = session(request, create=True)
        save(response, state)
        return workspace(state)

    @app.get(PREFIX + "/workspace", response_model=Workspace)
    def get_workspace(request: Request):
        return workspace(session(request))

    @app.get(PREFIX + "/alerts/{alert_id}", response_model=CaseView)
    def get_case(request: Request, alert_id: str, snapshot_revision: str):
        case = scoped(request, alert_id, snapshot_revision)
        return execute(case, Plan(intent="case_summary", root_account_id=case.root), snapshot_revision)

    @app.post(PREFIX + "/investigations", response_model=Investigation)
    def investigate(request: Request, body: Ask):
        state = session(request)
        case = scoped(request, body.alert_id, body.snapshot_revision, state=state)
        plan, source = resolve(
            case,
            body,
            sid=state.sid,
            budget=ai_budget,
            gemini=gemini_provider,
            deepseek=deepseek_provider,
        )
        request.state.plan_source = source
        return Investigation(
            result=execute(case, plan, body.snapshot_revision), plan=plan, plan_source=source
        )

    @app.post(PREFIX + "/explanations", response_model=Explanation)
    def explain_result(request: Request, body: ExplainRequest):
        state = session(request)
        case = scoped(request, body.alert_id, body.snapshot_revision, state=state)
        plan = check_scope(case, body.plan)
        view = execute(case, plan, body.snapshot_revision)
        if not view.evidence:
            raise HTTPException(422, "Kết quả này chưa có sự kiện để giải thích.")
        if not deepseek_active or explanation_provider is None:
            raise HTTPException(503, "Giải thích sâu hiện chưa khả dụng.")
        ai_budget.reserve(state.sid)
        try:
            return explain(view, plan, explanation_provider)
        except ProviderError as exc:
            raise HTTPException(
                503, "Chưa tạo được giải thích sâu. Bạn vẫn có thể xem bằng chứng bên dưới."
            ) from exc

    @app.post(PREFIX + "/reports", response_model=Report)
    def report(request: Request, body: ReportRequest):
        case = scoped(request, body.alert_id, body.snapshot_revision)
        plan = check_scope(case, body.plan or Plan(intent="case_summary", root_account_id=case.root))
        return render(execute(case, plan, body.snapshot_revision), plan)

    @app.post(PREFIX + "/simulations", response_model=Workspace)
    def simulate(request: Request, response: Response, body: StartSimulation):
        state = session(request).start(clock())
        save(response, state)
        return workspace(state)

    @app.post(PREFIX + "/reset", response_model=Workspace)
    def reset(request: Request, response: Response, body: Empty):
        state = session(request).reset()
        save(response, state)
        return workspace(state)

    app.mount("/", StaticFiles(directory=static, html=True, check_dir=False), name="web")
    return app


app = create_app()
