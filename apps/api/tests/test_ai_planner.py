import json
import logging
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import pytest
from apps.api.app.ai.budget import Budget, QuotaExceeded
from apps.api.app.ai.planner import default_suggestions
from apps.api.app.ai.providers import ProviderDecision, ProviderError
from apps.api.app.ai.providers.deepseek import DeepSeekProvider
from apps.api.app.ai.providers.gemini import GeminiProvider
from apps.api.app.contracts import Plan
from apps.api.app.graph.store import Case, load_seed
from apps.api.app.main import COOKIE, create_app
from fastapi.testclient import TestClient
from scripts.seed_demo import build


class FakeProvider:
    def __init__(self, handler, configured: bool = True):
        self._handler = handler
        self.configured = configured
        self.calls: list[tuple[str, str, float]] = []

    def plan(self, case: Case, prompt: str, timeout_s: float) -> ProviderDecision:
        self.calls.append((case.id, prompt, timeout_s))
        return self._handler(case, prompt, timeout_s)


@pytest.fixture
def seed_path():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "demo.sqlite"
        build(path)
        yield path


@pytest.fixture
def seed_cases(seed_path):
    return load_seed(seed_path)[1]


def _start_session(client: TestClient) -> dict:
    res = client.post("/api/v1/session", json={})
    assert res.status_code == 200
    return res.json()


def test_gemini_success(seed_path):
    gemini = FakeProvider(
        lambda case, prompt, timeout_s: ProviderDecision(
            action="plan",
            plan=Plan(
                intent="trace_flow",
                root_account_id="M101",
                window_hours=6,
                max_hops=2,
                include_shared_devices=False,
            ),
        )
    )
    with TestClient(create_app(seed_path, gemini=gemini, deepseek=None)) as client:
        ws = _start_session(client)
        assert ws["ai_mode"] == "live"
        ref = {"alert_id": "A01", "snapshot_revision": ws["snapshot_revision"]}
        res = client.post(
            "/api/v1/investigations",
            json={**ref, "prompt": "Kiểm tra giúp đường tiền từ M101 trong 6 giờ"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["plan_source"] == "gemini"
        assert body["plan"]["intent"] == "trace_flow"
        assert body["plan"]["root_account_id"] == "M101"
        assert body["plan"]["window_hours"] == 6
        assert body["plan"]["max_hops"] == 2
        assert len(gemini.calls) == 1
        assert 0 < gemini.calls[0][2] <= 4.0


@pytest.mark.parametrize("deepseek_error", [None, ProviderError("DeepSeek HTTP 429"), TimeoutError()])
def test_deepseek_is_primary_with_gemini_fallback(seed_path, deepseek_error):
    order = []

    def gemini_plan(case, prompt, timeout_s):
        order.append("gemini")
        return ProviderDecision(
            action="plan",
            plan=Plan(intent="cycle", root_account_id="M401", window_hours=24, max_hops=3),
        )

    def deepseek_plan(case, prompt, timeout_s):
        order.append("deepseek")
        if deepseek_error is not None:
            raise deepseek_error
        return ProviderDecision(action="plan", plan=Plan(intent="cycle", root_account_id="M401"))

    deepseek = FakeProvider(deepseek_plan)
    deepseek.is_deploy = True
    gemini = FakeProvider(gemini_plan)
    with TestClient(create_app(seed_path, gemini=gemini, deepseek=deepseek)) as client:
        ws = _start_session(client)
        ref = {"alert_id": "A04", "snapshot_revision": ws["snapshot_revision"]}
        res = client.post(
            "/api/v1/investigations",
            json={**ref, "prompt": "Xem dòng tiền có khép vòng trong ngày không"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["plan_source"] == ("deepseek" if deepseek_error is None else "gemini")
        assert body["plan"]["intent"] == "cycle"
        assert len(deepseek.calls) == 1
        assert 0 < deepseek.calls[0][2] <= 5.0
        if deepseek_error is None:
            assert order == ["deepseek"]
        else:
            assert order == ["deepseek", "gemini"]
            assert 0 < gemini.calls[0][2] <= 4.0


def test_both_providers_429_falls_back_to_template_and_clarify(seed_path, seed_cases):
    def rate_limited(case, prompt, timeout_s):
        raise ProviderError("HTTP 429")

    with TestClient(
        create_app(
            seed_path,
            gemini=FakeProvider(rate_limited),
            deepseek=FakeProvider(rate_limited),
        )
    ) as client:
        ws = _start_session(client)
        ref = {"alert_id": "A01", "snapshot_revision": ws["snapshot_revision"]}

        matched = client.post(
            "/api/v1/investigations",
            json={**ref, "prompt": "Lần theo đường tiền từ M101 trong 6 giờ, 2 bước"},
        )
        assert matched.status_code == 200
        assert matched.json()["plan_source"] == "template"
        assert matched.json()["plan"]["root_account_id"] == "M101"
        assert matched.json()["plan"]["window_hours"] == 6
        assert matched.json()["plan"]["max_hops"] == 2

        unmatched = client.post(
            "/api/v1/investigations",
            json={**ref, "prompt": "Hồ sơ này sao rồi"},
        )
        assert unmatched.status_code == 422
        err = unmatched.json()
        assert err["code"] == "clarify"
        assert err["suggestions"] == default_suggestions(seed_cases["A01"])


def test_out_of_scope_account_from_llm_rejected_by_check_scope(seed_path):
    hallucinating_gemini = FakeProvider(
        lambda case, prompt, timeout_s: ProviderDecision(
            action="plan",
            plan=Plan(intent="trace_flow", root_account_id="M999", window_hours=24, max_hops=3),
        )
    )
    with TestClient(create_app(seed_path, gemini=hallucinating_gemini, deepseek=None)) as client:
        ws = _start_session(client)
        ref = {"alert_id": "A01", "snapshot_revision": ws["snapshot_revision"]}
        res = client.post(
            "/api/v1/investigations",
            json={**ref, "prompt": "Truy vết giao dịch nghi ngờ chính của hồ sơ này"},
        )
        assert res.status_code == 422
        body = res.json()
        assert body["code"] == "clarify"
        assert len(body["suggestions"]) == 4


def test_session_and_daily_quota_exhaustion_keeps_quick_plan_working(seed_path):
    gemini = FakeProvider(
        lambda case, prompt, timeout_s: ProviderDecision(
            action="clarify",
            clarify_message="Vui lòng nêu rõ hơn.",
        )
    )
    budget = Budget(rpm_per_session=2, daily_quota=10)
    with TestClient(create_app(seed_path, gemini=gemini, deepseek=None, budget=budget)) as client:
        ws = _start_session(client)
        ref = {"alert_id": "A01", "snapshot_revision": ws["snapshot_revision"]}

        for _ in range(2):
            r = client.post("/api/v1/investigations", json={**ref, "prompt": "Hồ sơ này thế nào?"})
            assert r.status_code == 422

        exhausted = client.post("/api/v1/investigations", json={**ref, "prompt": "Hồ sơ này thế nào?"})
        assert exhausted.status_code == 429
        err = exhausted.json()
        assert err["code"] == "ai_quota_exceeded"
        assert len(err["suggestions"]) == 4

        quick = client.post(
            "/api/v1/investigations",
            json={
                **ref,
                "quick_plan": {
                    "intent": "trace_flow",
                    "root_account_id": "V001",
                    "include_shared_devices": True,
                },
            },
        )
        assert quick.status_code == 200
        assert quick.json()["plan_source"] == "quick_action"

        exact = client.post(
            "/api/v1/investigations",
            json={
                **ref,
                "prompt": "Tóm tắt hồ sơ này và cho tôi xem những giao dịch làm bằng chứng",
            },
        )
        assert exact.status_code == 200
        assert exact.json()["plan_source"] == "template"

    now_utc = [1_700_000_000.0]
    daily_budget = Budget(rpm_per_session=10, daily_quota=1, utc_clock=lambda: now_utc[0])
    daily_budget.reserve("s1")
    with pytest.raises(QuotaExceeded):
        daily_budget.reserve("s2")
    now_utc[0] += 86400.0
    daily_budget.reserve("s2")


def test_proxy_forwarded_origin_headers(seed_path, monkeypatch):
    with TestClient(create_app(seed_path, gemini=None, deepseek=None)) as client:
        ok = client.post(
            "/api/v1/session",
            headers={
                "Origin": "https://demo.example",
                "X-Forwarded-Proto": "https, http",
                "X-Forwarded-Host": "demo.example, internal.local",
            },
            json={},
        )
        assert ok.status_code == 200

        bad = client.post(
            "/api/v1/session",
            headers={
                "Origin": "https://evil.example",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "demo.example",
            },
            json={},
        )
        assert bad.status_code == 403

        monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")
        rejected_when_untrusted = client.post(
            "/api/v1/session",
            headers={
                "Origin": "https://demo.example",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "demo.example",
            },
            json={},
        )
        assert rejected_when_untrusted.status_code == 403


def test_api_logs_are_privacy_safe_json(seed_path, caplog):
    secret_prompt = "SECRET_INVESTIGATOR_PROMPT_TOKEN_987654"
    gemini = FakeProvider(
        lambda case, prompt, timeout_s: ProviderDecision(
            action="plan",
            plan=Plan(intent="case_summary", root_account_id=case.root),
        )
    )
    with (
        caplog.at_level(logging.INFO, logger="fraud_copilot.api"),
        TestClient(create_app(seed_path, gemini=gemini, deepseek=None)) as client,
    ):
        ws = _start_session(client)
        cookie_val = client.cookies.get(COOKIE)
        assert cookie_val
        ref = {"alert_id": "A01", "snapshot_revision": ws["snapshot_revision"]}
        res = client.post("/api/v1/investigations", json={**ref, "prompt": secret_prompt})
        assert res.status_code == 200

    api_records = [r for r in caplog.records if r.name == "fraud_copilot.api"]
    assert len(api_records) >= 2
    parsed = [json.loads(r.getMessage()) for r in api_records]
    inv_log = next(entry for entry in parsed if entry["path"] == "/api/v1/investigations")
    assert set(inv_log.keys()) == {"request_id", "method", "path", "status", "latency_ms", "plan_source"}
    assert inv_log["method"] == "POST"
    assert inv_log["status"] == 200
    assert inv_log["plan_source"] == "gemini"
    assert isinstance(inv_log["latency_ms"], float)

    combined = "\n".join(r.getMessage() for r in caplog.records)
    assert secret_prompt not in combined
    assert cookie_val not in combined


def test_http_providers_with_mock_transport(seed_cases):
    case = seed_cases["A01"]

    def gemini_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "test-gemini-key"
        body = json.loads(request.content.decode("utf-8"))
        assert body["generationConfig"]["temperature"] == 0
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "action": "plan",
                                            "intent": "trace_flow",
                                            "root_account_id": "V001",
                                            "window_hours": 24,
                                            "max_hops": 2,
                                            "include_shared_devices": True,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            },
        )

    gemini = GeminiProvider(api_key="test-gemini-key", transport=httpx.MockTransport(gemini_handler))
    decision = gemini.plan(case, "Truy vết dòng tiền", timeout_s=3.0)
    assert decision.action == "plan"
    assert decision.plan is not None
    assert decision.plan.max_hops == 2
    assert decision.plan.include_shared_devices is True

    def deepseek_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-ds-key"
        body = json.loads(request.content.decode("utf-8"))
        assert body["response_format"] == {"type": "json_object"}
        assert body["temperature"] == 0
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "action": "clarify",
                                    "clarify_message": "Cần chọn rõ ý định điều tra.",
                                }
                            )
                        }
                    }
                ]
            },
        )

    deepseek = DeepSeekProvider(api_key="test-ds-key", transport=httpx.MockTransport(deepseek_handler))
    ds_decision = deepseek.plan(case, "Sao rồi", timeout_s=2.0)
    assert ds_decision.action == "clarify"
    assert ds_decision.clarify_message == "Cần chọn rõ ý định điều tra."


def test_deploy_deepseek_request(seed_cases):
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api-cdn.deploy.com/api/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer deploy-key"
        body = json.loads(request.content)
        assert body["model"] == "deepseek-ai/deepseek-v4.1-flash-1017"
        assert body["reasoning_effort"] == "none"
        assert "response_format" not in body
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"action":"clarify"}'}}]})

    provider = DeepSeekProvider(
        api_key="deploy-key",
        model="deepseek-ai/deepseek-v4.1-flash-1017",
        base_url="https://api-cdn.deploy.com/api/v1",
        transport=httpx.MockTransport(handler),
    )
    assert provider.is_deploy
    assert provider.plan(seed_cases["A01"], "Sao rồi", timeout_s=8).action == "clarify"


@pytest.mark.parametrize(
    ("text", "citation", "status"),
    [
        ("Có lượt chuyển tiếp từ tài khoản nhận tiền.", "S1", 200),
        ("Có lượt chuyển tiếp từ tài khoản nhận tiền.", "S99", 503),
        ("Có khoản chuyển thêm 999 đồng.", "S1", 503),
    ],
)
def test_explanation_uses_scoped_evidence_and_high_reasoning(seed_path, text, citation, status):
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["reasoning_effort"] == "high"
        sent = json.loads(payload["messages"][1]["content"])
        assert sent["evidence"]["S1"]["entity_ids"] == ["V001", "M101"]
        assert sent["evidence"]["S1"]["amount_vnd"] == 18000000
        reply = json.dumps({"points": [{"text": text, "evidence_ids": [citation]}]})
        return httpx.Response(
            200, json={"choices": [{"message": {"content": reply, "reasoning_content": "internal"}}]}
        )

    deepseek = DeepSeekProvider(
        "fixture-key",
        base_url="https://api-cdn.deploy.com/api/v1",
        transport=httpx.MockTransport(handler),
    )
    with TestClient(create_app(seed_path, gemini=None, deepseek=deepseek)) as client:
        ws = _start_session(client)
        assert ws["can_explain"]
        body = {
            "alert_id": "A01",
            "snapshot_revision": ws["snapshot_revision"],
            "plan": {"intent": "trace_flow", "root_account_id": "V001"},
        }
        assert (
            client.post("/api/v1/explanations", json={**body, "snapshot_revision": "old"}).status_code == 409
        )
        response = client.post("/api/v1/explanations", json=body)
        assert response.status_code == status
        if status == 200:
            assert response.json() == {"points": [{"text": text, "evidence_ids": ["T101"]}]}


def test_markdown_report_contains_table_and_summary_stats(seed_path):
    with TestClient(create_app(seed_path, gemini=None, deepseek=None)) as client:
        ws = _start_session(client)
        assert ws["ai_mode"] == "template"
        assert all(c["origin"] == "control" for c in ws["controls"])
        ref = {"alert_id": "A01", "snapshot_revision": ws["snapshot_revision"]}
        plan = {"intent": "trace_flow", "root_account_id": "V001", "include_shared_devices": True}
        rep = client.post("/api/v1/reports", json={**ref, "plan": plan}).json()
        md = rep["markdown"]
        assert "| Thời gian (GMT+7) | Mã | Loại sự kiện | Luồng thực thể | Chi tiết |" in md
        assert "3 giao dịch (42.100.000 VND)" in md
        assert "2 sự kiện thiết bị" in md
        assert "T104" not in md
        for eid in rep["evidence_ids"]:
            assert eid in md


def test_workspace_separates_control_origin_cases(seed_path, monkeypatch):
    version, loaded = load_seed(seed_path)
    seed_only = {cid: case for cid, case in loaded.items() if case.origin == "seed"}
    control_case = replace(loaded["A05"], id="C99", origin="control")
    mixed = {**seed_only, "C99": control_case}
    monkeypatch.setattr("apps.api.app.main.load_seed", lambda _: (version, mixed))

    with TestClient(create_app(seed_path, gemini=None, deepseek=None)) as client:
        ws = _start_session(client)
        assert len(ws["alerts"]) == 5
        assert [c["id"] for c in ws["controls"]] == ["C99"]
        res = client.get(
            "/api/v1/alerts/C99",
            params={"snapshot_revision": ws["snapshot_revision"]},
        )
        assert res.status_code == 200
        assert res.json()["alert"]["id"] == "C99"
