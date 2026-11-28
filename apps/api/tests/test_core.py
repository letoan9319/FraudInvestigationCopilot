import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from apps.api.app.contracts import Plan
from apps.api.app.demo.state import Session, Timeline
from apps.api.app.graph.analysis import execute, summary
from apps.api.app.graph.store import load_seed
from apps.api.app.main import create_app
from fastapi.testclient import TestClient
from scripts.seed_demo import DATA, build


@pytest.fixture
def seed():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "demo.sqlite"
        build(path)
        yield path


@pytest.fixture
def cases(seed):
    return load_seed(seed)[1]


def test_repeatable_seed(seed):
    manifest = build(seed.with_name("other.sqlite"))
    with closing(sqlite3.connect(seed)) as db:
        assert json.loads(db.execute("SELECT manifest FROM metadata").fetchone()[0]) == manifest
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("cid", ["A01", "A02", "A03", "A04", "A05"])
def test_golden(cases, cid):
    expected = json.loads((DATA / "golden_cases.json").read_text(encoding="utf-8"))[cid]
    case = cases[cid]
    view = execute(case, Plan(intent="case_summary", root_account_id=case.root), "r0")
    assert view.alert.score == expected["points"]
    assert [(f.rule, f.evidence_ids) for f in view.findings] == [(expected["rule"], expected["evidence"])]
    ids = {e.id for e in view.evidence}
    assert {e.id for e in view.graph.edges} == ids
    assert all(ids.issuperset(f.evidence_ids) for f in view.findings)
    assert view.trace_paths == []


def test_ordered_trace_and_parallel_edges(cases):
    plan = Plan(intent="trace_flow", root_account_id="V001", include_shared_devices=True)
    traced = execute(cases["A01"], plan, "r0")
    assert traced.trace_paths == [["T101", "T102", "T103"]]
    assert {e.id for e in traced.evidence} == {
        "T101",
        "T102",
        "T103",
        "E101",
        "E102",
    }
    repeated = execute(cases["A03"], Plan(intent="trace_flow", root_account_id="M301"), "r0")
    assert [e.id for e in repeated.graph.edges if e.target == "M302"] == ["T301", "T304"]
    assert repeated.trace_paths == [["T301"], ["T302"], ["T303"], ["T304"]]
    assert {eid for path in repeated.trace_paths for eid in path} == {e.id for e in repeated.evidence}


@pytest.mark.parametrize("change", ["refund", "reverse", "failed"])
def test_cycle_controls(cases, change):
    case = cases["A04"]
    last = case.events[-1]
    updates = {
        "refund": {"channel": "REFUND"},
        "reverse": {"ts": case.events[0].ts - timedelta(minutes=1)},
        "failed": {"status": "FAILED"},
    }
    case = replace(case, events=(*case.events[:-1], replace(last, **updates[change])))
    assert summary(case).score == 0


def test_live_batches(cases):
    timeline = Timeline(DATA / "sim_timeline.json")
    state = Session.create().start(100)
    for seconds, score in [(0, 0), (1, 25), (2.5, 45), (4, 45)]:
        rev, phase, _, live = timeline.snapshot(state, 100 + seconds, "seed", cases["A01"].as_of)
        assert summary(live).score == score
        assert phase == ("complete" if seconds >= 2.5 else "running")
        assert rev.endswith(str({0: 1, 25: 2, 45: 3}[score]))


def test_report_scope_and_validation(seed):
    with TestClient(create_app(seed)) as client:
        prefix = "/api/v1"
        assert client.get(prefix + "/workspace").status_code == 401
        workspace = client.post(prefix + "/session", json={}).json()
        ref = {"alert_id": "A01", "snapshot_revision": workspace["snapshot_revision"]}
        plan = {"intent": "trace_flow", "root_account_id": "V001", "include_shared_devices": True}
        result = client.post(prefix + "/investigations", json={**ref, "quick_plan": plan}).json()
        assert result["plan_source"] == "quick_action"
        assert result["result"]["trace_paths"] == [["T101", "T102", "T103"]]
        report = client.post(prefix + "/reports", json={**ref, "plan": result["plan"]}).json()
        assert report["evidence_ids"] == [e["id"] for e in result["result"]["evidence"]]
        for eid in report["evidence_ids"]:
            assert eid in report["markdown"]
        assert "T104" not in report["markdown"]
        for bad in [
            {"prompt": " "},
            {"prompt": "hỏi", "quick_plan": plan},
            {"quick_plan": {**plan, "max_hops": 99}},
            {"quick_plan": {**plan, "window_hours": True}},
            {"quick_plan": {**plan, "window_hours": 1.5}},
            {"prompt": None, "quick_plan": plan},
            {"quick_plan": {**plan, "root_account_id": "M201"}},
            {"prompt": "Cần làm rõ"},
        ]:
            res = client.post(prefix + "/investigations", json={**ref, **bad})
            assert res.status_code == 422
            assert res.json()["request_id"] == res.headers["X-Request-ID"]
        assert (
            client.post(
                prefix + "/session", headers={"Origin": "https://outside.example"}, json={}
            ).status_code
            == 403
        )


def test_session_isolation_and_stale_revision(seed):
    now = [1000.0]
    app = create_app(seed, clock=lambda: now[0])
    base = "/api/v1"
    with TestClient(app) as first, TestClient(app) as other:
        first.post(base + "/session", json={})
        clean = other.post(base + "/session", json={}).json()
        run = first.post(base + "/simulations", json={"scenario_id": "LIVE_POLICE"}).json()
        assert len(run["alerts"]) == 5
        now[0] += 3
        done = first.post(base + "/simulations", json={"scenario_id": "LIVE_POLICE"}).json()
        assert done["run_id"] == run["run_id"] and len(done["alerts"]) == 6
        live = done["alerts"][0]["id"]
        assert (
            other.get(
                base + "/alerts/" + live, params={"snapshot_revision": clean["snapshot_revision"]}
            ).status_code
            == 404
        )
        reset = first.post(base + "/reset", json={}).json()
        assert len(reset["alerts"]) == 5
        assert (
            first.post(
                base + "/reports", json={"alert_id": live, "snapshot_revision": done["snapshot_revision"]}
            ).status_code
            == 409
        )
        assert first.post(base + "/reset", json={}).json() == reset
        assert other.get(base + "/workspace").json() == clean
