import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from apps.api.app.contracts import Plan
from apps.api.app.graph.analysis import execute, summary, transfers, walk
from apps.api.app.graph.store import Case, Event, load_seed
from scripts.seed_demo import DATA, build


@pytest.fixture
def seed_db():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "demo.sqlite"
        manifest = build(path)
        yield path, manifest


def test_14d_generator_scale_and_seed_determinism(seed_db):
    path, manifest = seed_db
    counts = manifest["counts"]
    assert 300 <= counts["accounts"] <= 360
    assert 160 <= counts["devices"] <= 200
    assert 70 <= counts["ips"] <= 95
    assert 40 <= counts["merchants"] <= 55
    assert 3000 <= counts["transactions"] <= 3500
    assert counts["alerts"] == 10

    # Same seed produces byte-equivalent manifest and identical rows
    same_path = path.with_name("same.sqlite")
    same_manifest = build(same_path)
    assert same_manifest == manifest

    # Different seed alters background ledger while keeping A01-A05 identical
    other_path = path.with_name("other.sqlite")
    other_manifest = build(other_path, seed=999999)
    assert other_manifest["seed"] == 999999
    assert other_manifest["sha256"] != manifest["sha256"]
    assert other_manifest["counts"] == manifest["counts"]

    with closing(sqlite3.connect(other_path)) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        bg_tx_count = db.execute("SELECT COUNT(*) FROM transactions WHERE alert_id IS NULL").fetchone()[0]
        assert bg_tx_count >= 3000
        min_ts, max_ts = db.execute(
            "SELECT MIN(ts_utc), MAX(ts_utc) FROM transactions WHERE alert_id IS NULL"
        ).fetchone()
        as_of = datetime.fromisoformat(manifest["as_of"])
        assert as_of - timedelta(days=14) <= datetime.fromisoformat(min_ts) < as_of - timedelta(days=12)
        assert datetime.fromisoformat(max_ts) < as_of

    _, cases_a = load_seed(path)
    _, cases_b = load_seed(other_path)
    for cid in ("A01", "A02", "A03", "A04", "A05"):
        assert cases_a[cid] == cases_b[cid]
        view_a = execute(cases_a[cid], Plan(intent="case_summary", root_account_id=cases_a[cid].root), "r0")
        view_b = execute(cases_b[cid], Plan(intent="case_summary", root_account_id=cases_b[cid].root), "r0")
        assert view_a == view_b


@pytest.mark.parametrize("cid", ["C01", "C02", "C03", "C04", "C05"])
def test_control_cases_score_zero(seed_db, cid):
    path, _ = seed_db
    _, cases = load_seed(path)
    golden_controls = json.loads((DATA / "golden_cases.json").read_text(encoding="utf-8"))["controls"]
    case = cases[cid]
    assert case.origin == "control"
    view = execute(case, Plan(intent="case_summary", root_account_id=case.root), "r0")
    assert view.alert.score == golden_controls[cid]["points"] == 0
    assert view.alert.severity == "LOW"
    assert view.findings == []


def test_merchant_fan_in_still_fires_when_merchant_fans_out():
    as_of = datetime(2026, 11, 26, 14, 0, tzinfo=UTC)
    events = (
        Event("T1", "transaction", "U1", "M1", as_of - timedelta(minutes=25), 500000),
        Event("T2", "transaction", "U2", "M1", as_of - timedelta(minutes=22), 500000),
        Event("T3", "transaction", "U3", "M1", as_of - timedelta(minutes=19), 500000),
        Event("T4", "transaction", "U4", "M1", as_of - timedelta(minutes=16), 500000),
        Event("T5", "transaction", "M1", "X1", as_of - timedelta(minutes=10), 600000),
        Event("T6", "transaction", "M1", "X2", as_of - timedelta(minutes=8), 600000),
        Event("T7", "transaction", "M1", "X3", as_of - timedelta(minutes=5), 600000),
    )
    case = Case(
        "M-ABUSE",
        "Merchant mule",
        "M1",
        "Merchant fans out to non-settlement accounts.",
        as_of,
        events,
        account_kinds=(("M1", "merchant"), ("S1", "settlement")),
        merchant_pairs=(("M1", "S1"),),
    )
    view = execute(case, Plan(intent="case_summary", root_account_id="M1"), "r0")
    rules = {f.rule for f in view.findings}
    assert rules == {"fan_in", "fan_out"}
    assert view.alert.score == 25


def test_non_root_subgraph_cycle_detection():
    as_of = datetime(2026, 11, 26, 14, 0, tzinfo=UTC)
    events = (
        Event("T0", "transaction", "V", "M1", as_of - timedelta(minutes=40), 10000000),
        Event("T1", "transaction", "M1", "M2", as_of - timedelta(minutes=30), 9000000),
        Event("T2", "transaction", "M2", "M3", as_of - timedelta(minutes=20), 8500000),
        Event("T3", "transaction", "M3", "M1", as_of - timedelta(minutes=10), 8200000),
    )
    case = Case("CYC-SUB", "Downstream cycle", "V", "Cycle below victim root.", as_of, events)

    summary_view = execute(case, Plan(intent="case_summary", root_account_id="V"), "r0")
    assert summary_view.alert.score == 20
    assert [(f.rule, f.evidence_ids) for f in summary_view.findings] == [
        ("cycle", ["T1", "T2", "T3"])
    ]

    cycle_root_view = execute(case, Plan(intent="cycle", root_account_id="V"), "r0")
    assert [(f.rule, f.evidence_ids) for f in cycle_root_view.findings] == [
        ("cycle", ["T1", "T2", "T3"])
    ]

    cycle_m2_view = execute(case, Plan(intent="cycle", root_account_id="M2"), "r0")
    assert [(f.rule, f.evidence_ids) for f in cycle_m2_view.findings] == [
        ("cycle", ["T1", "T2", "T3"])
    ]


def test_shared_devices_sliding_24h_in_72h_window():
    as_of = datetime(2026, 11, 26, 14, 0, tzinfo=UTC)
    events = (
        Event("T1", "transaction", "V1", "M1", as_of - timedelta(hours=50), 2000000),
        Event("T2", "transaction", "V1", "M2", as_of - timedelta(hours=49), 2000000),
        Event("E1", "device_event", "M1", "D99", as_of - timedelta(hours=48)),
        Event("E2", "device_event", "M2", "D99", as_of - timedelta(hours=36)),
    )
    case = Case("SD-72", "Older shared device", "V1", "Shared 48h/36h ago.", as_of, events)

    view_24 = execute(case, Plan(intent="shared_device", root_account_id="V1", window_hours=24), "r0")
    assert view_24.findings == []

    view_72 = execute(case, Plan(intent="shared_device", root_account_id="V1", window_hours=72), "r0")
    assert [(f.rule, f.evidence_ids) for f in view_72.findings] == [("shared_device", ["E1", "E2"])]
    assert "V1" not in {n.id for n in view_72.graph.nodes}

    # Events >24h apart inside a 72h window must NOT trigger shared_device
    far_case = replace(
        case,
        events=(
            events[0],
            events[1],
            Event("E1", "device_event", "M1", "D99", as_of - timedelta(hours=70)),
            Event("E2", "device_event", "M2", "D99", as_of - timedelta(hours=10)),
        ),
    )
    view_far = execute(far_case, Plan(intent="shared_device", root_account_id="V1", window_hours=72), "r0")
    assert view_far.findings == []


def test_new_device_multi_transfer_evidence_capture():
    as_of = datetime(2026, 11, 26, 14, 0, tzinfo=UTC)
    case = Case(
        "ND-MULTI",
        "Multi transfer after new device",
        "V1",
        "Multiple outgoing transfers after new device login.",
        as_of,
        (
            Event("E0", "device_event", "V1", "D-OLD", as_of - timedelta(days=2)),
            Event("E1", "device_event", "V1", "D-NEW", as_of - timedelta(minutes=35)),
            Event("T1", "transaction", "V1", "M1", as_of - timedelta(minutes=25), 4000000),
            Event("T2", "transaction", "V1", "M2", as_of - timedelta(minutes=10), 3500000),
            Event("T-LATE", "transaction", "V1", "M3", as_of - timedelta(minutes=1), 1000000),
        ),
    )
    view = execute(case, Plan(intent="case_summary", root_account_id="V1"), "r0")
    nd = [f for f in view.findings if f.rule == "new_device"]
    assert len(nd) == 1
    assert nd[0].evidence_ids == ["E1", "T1", "T2"]
    assert view.alert.score == 15


def test_fan_group_multi_match_across_accounts():
    as_of = datetime(2026, 11, 26, 14, 0, tzinfo=UTC)
    events = (
        Event("T1", "transaction", "S1", "H1", as_of - timedelta(minutes=20), 500000),
        Event("T2", "transaction", "S2", "H1", as_of - timedelta(minutes=18), 500000),
        Event("T3", "transaction", "S3", "H1", as_of - timedelta(minutes=16), 500000),
        Event("T4", "transaction", "S4", "H1", as_of - timedelta(minutes=14), 500000),
        Event("T5", "transaction", "S5", "H2", as_of - timedelta(minutes=12), 500000),
        Event("T6", "transaction", "S6", "H2", as_of - timedelta(minutes=10), 500000),
        Event("T7", "transaction", "S7", "H2", as_of - timedelta(minutes=8), 500000),
        Event("T8", "transaction", "S8", "H2", as_of - timedelta(minutes=6), 500000),
    )
    case = Case("FAN-2", "Two fan-in hubs", "H1", "Two hubs collect from 4 senders each.", as_of, events)
    view = execute(case, Plan(intent="case_summary", root_account_id="H1"), "r0")
    fan_in = [f for f in view.findings if f.rule == "fan_in"]
    assert len(fan_in) == 1
    assert fan_in[0].evidence_ids == ["T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8"]


def test_walk_budget_preserves_partial_prefix():
    as_of = datetime(2026, 11, 26, 14, 0, tzinfo=UTC)
    events = [Event("T0", "transaction", "V", "HUB", as_of - timedelta(minutes=100), 1000000)]
    # 210 earlier-timestamp edges from HUB so DFS exhausts inspected>=200 before recording a child path
    for i in range(210):
        events.append(
            Event(
                f"TB{i:03d}",
                "transaction",
                "HUB",
                f"X{i:03d}",
                as_of - timedelta(minutes=200 + i),
                100000,
            )
        )
    paths, limited = walk(transfers(events), "V", 3, False)
    assert limited is True
    assert [[e.id for e in path] for path in paths] == [["T0"]]


def test_truncation_preserves_findings_and_sets_flag():
    as_of = datetime(2026, 11, 26, 14, 0, tzinfo=UTC)
    # 70 distinct background nodes before the actual finding events
    events = [
        Event(
            f"BG{i:03d}",
            "transaction",
            f"SRC{i:03d}",
            f"DST{i:03d}",
            as_of - timedelta(minutes=120 + i),
            100000,
        )
        for i in range(40)
    ]
    events.extend(
        [
            Event("T-ROOT", "transaction", "V0", "M1", as_of - timedelta(minutes=20), 5000000),
            Event("E-F1", "device_event", "M1", "D-SHARED", as_of - timedelta(minutes=10)),
            Event("E-F2", "device_event", "M2", "D-SHARED", as_of - timedelta(minutes=9)),
        ]
    )
    case = Case("TRUNC", "Large graph with finding", "V0", "More than 60 nodes.", as_of, tuple(events))
    view = execute(case, Plan(intent="case_summary", root_account_id="V0"), "r0")
    assert view.graph.truncated is True
    assert len(view.graph.nodes) <= 60
    assert view.alert.score == 25
    assert [(f.rule, f.evidence_ids) for f in view.findings] == [("shared_device", ["E-F1", "E-F2"])]
    ev_ids = {e.id for e in view.evidence}
    assert {"E-F1", "E-F2"} <= ev_ids


def test_no_orphan_root_in_a01_shared_device(seed_db):
    path, _ = seed_db
    _, cases = load_seed(path)
    view = execute(cases["A01"], Plan(intent="shared_device", root_account_id="V001"), "r0")
    node_ids = {n.id for n in view.graph.nodes}
    assert "V001" not in node_ids
    assert node_ids == {"M102", "M103", "D007"}


def test_summary_cache_recomputes_on_replace(seed_db):
    path, _ = seed_db
    _, cases = load_seed(path)
    base = cases["A01"]
    assert summary(base).score == 25
    modified = replace(base, events=tuple(e for e in base.events if e.kind != "device_event"))
    assert summary(modified).score == 0
    assert summary(base).score == 25
