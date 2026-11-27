import os
import secrets
import sqlite3
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, URLSafeTimedSerializer
from starlette.exceptions import HTTPException

from .ai.planner import Clarify, check_scope, resolve
from .contracts import (
    Ask,
    CaseView,
    Empty,
    Error,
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
from .graph.store import Case, load_seed
from .reports.markdown import render

ROOT = Path(__file__).resolve().parents[3]
COOKIE = "fraud_demo"
TTL = 7200
PREFIX = "/api/v1"


def create_app(dataset: Path | None = None, clock: Callable[[], float] = time.time) -> FastAPI:
    path = dataset or ROOT / "data/demo.sqlite"
    static = ROOT / "apps/web/dist"
    secure = os.getenv("COOKIE_SECURE", "false").lower() == "true"
    secret = os.getenv("SESSION_SECRET")
    if secure and not secret:
        raise ValueError("SESSION_SECRET is required for HTTPS deployments")
    signer = URLSafeTimedSerializer(secret or secrets.token_hex(32), salt="demo-analyst-v1")
    seed: dict[str, Case] = {}
    version = "unavailable"
    timeline = Timeline(ROOT / "data/sim_timeline.json")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal version, seed
        try:
            version, seed = load_seed(path)
        except (sqlite3.Error, OSError, ValueError, TypeError, IndexError, KeyError):
            seed = {}
        yield

    app = FastAPI(
        title="Fraud Investigation Copilot",
        version="0.1.0",
        lifespan=lifespan,
        responses={code: {"model": Error} for code in [401, 403, 404, 409, 413, 415, 422, 503]},
    )

    def fail(request: Request, status: int, code: str, message: str) -> JSONResponse:
        payload = Error(code=code, message=message, request_id=request.state.request_id)
        return JSONResponse(
            payload.model_dump(),
            status_code=status,
            headers={"Cache-Control": "no-store", "X-Request-ID": request.state.request_id},
        )

    @app.middleware("http")
    async def envelope(request: Request, call_next):
        request.state.request_id = uuid4().hex
        if request.url.path.startswith(PREFIX) and request.method == "POST":
            origin = request.headers.get("origin")
            if origin and (urlsplit(origin).scheme, urlsplit(origin).netloc) != (
                request.url.scheme,
                request.url.netloc,
            ):
                return fail(request, 403, "origin", "Nguồn yêu cầu không khớp.")
            size = request.headers.get("content-length", "")
            if not size.isdigit() or int(size) > 8192 or "transfer-encoding" in request.headers:
                return fail(
                    request, 413, "body_size", "Yêu cầu JSON phải có kích thước xác định, tối đa 8 KB."
                )
            if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                return fail(request, 415, "content_type", "Yêu cầu nội dung JSON.")
        res = await call_next(request)
        res.headers["X-Request-ID"] = request.state.request_id
        if request.url.path.startswith(PREFIX):
            res.headers["Cache-Control"] = "no-store"
        return res

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return fail(request, exc.status_code, f"http_{exc.status_code}", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return fail(request, 422, "invalid_request", "Kiểm tra trường nhập, kiểu dữ liệu và phạm vi giá trị.")

    @app.exception_handler(Clarify)
    async def clarify(request: Request, exc: Clarify):
        return fail(request, 422, "clarify", str(exc))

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
        alerts = [summary(case) for case in seed.values()]
        preview = None
        if live:
            result = execute(live, Plan(intent="case_summary", root_account_id=live.root), rev)
            preview = result.graph
            if result.alert.severity == "HIGH":
                alerts.insert(0, result.alert)
        return Workspace(
            snapshot_revision=rev,
            alerts=alerts,
            phase=phase,
            run_id=run,
            default_alert_id="A01",
            simulation_preview=preview,
        )

    def scoped(request: Request, cid: str, requested_rev: str) -> Case:
        rev, _, _, live = snapshot(session(request))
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
        case = scoped(request, body.alert_id, body.snapshot_revision)
        plan, source = resolve(case, body)
        return Investigation(
            result=execute(case, plan, body.snapshot_revision), plan=plan, plan_source=source
        )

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
