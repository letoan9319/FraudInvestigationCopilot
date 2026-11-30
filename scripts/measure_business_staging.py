"""Compare workspace p95 for the isolated rules and scoped LedgerSAGE APIs."""

import argparse
import json
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter

import httpx

ROUNDS = 3
REQUESTS = 500
WARMUP = 50


def workspace(client: httpx.Client) -> dict:
    response = client.post("/api/v1/session", json={})
    response.raise_for_status()
    return response.json()


def verify_modes(rules: dict, scoped: dict, client: httpx.Client, shadow: dict) -> list[str]:
    if rules["alerts"] != scoped["alerts"] or rules["controls"] != scoped["controls"]:
        raise ValueError("The two services must expose the same rule scores and order")
    expected = {
        case_id: row["shadow_score"] for case_id, row in shadow["cases"].items() if row["kind"] == "seed"
    }
    ranking = scoped.get("gnn_ranking")
    if (rules.get("gnn_ranking") is not None or not ranking
            or ranking["scope"] != "payroll_refund" or ranking["scores"] != expected
            or ranking["model_version"] != shadow["model_version"]):
        raise ValueError("Unexpected scoped score artifact")
    rule_ids = [alert["id"] for alert in rules["alerts"] if alert["id"] not in expected]
    if set(rule_ids) != set(shadow["alerts_outside_scope"]):
        raise ValueError("The cases left under the rules differ from the shadow snapshot")
    if next(case["score"] for case in scoped["controls"] if case["id"] == "C04") != 0:
        raise ValueError("Rule score for C04 changed")
    trace = client.post("/api/v1/investigations", json={
        "alert_id": "A01", "snapshot_revision": scoped["snapshot_revision"],
        "quick_plan": {"intent": "trace_flow", "root_account_id": "V001", "include_shared_devices": True},
    })
    trace.raise_for_status()
    if trace.json()["result"]["trace_paths"] != [["T101", "T102", "T103"]]:
        raise ValueError("The A01 evidence chain changed")
    return rule_ids


def measure(rules_url: str, scoped_url: str, shadow: dict) -> dict:
    with (
        httpx.Client(base_url=rules_url, trust_env=False) as baseline,
        httpx.Client(base_url=scoped_url, trust_env=False) as ledger,
    ):
        rule_ids = verify_modes(workspace(baseline), workspace(ledger), ledger, shadow)
        clients = (baseline, ledger)
        blocks = []
        for block in range(ROUNDS):
            times: tuple[list[float], list[float]] = ([], [])
            for index in range(REQUESTS + WARMUP):
                order = (0, 1) if (block + index) % 2 else (1, 0)
                for variant in order:
                    start = perf_counter()
                    response = clients[variant].get("/api/v1/workspace")
                    elapsed = (perf_counter() - start) * 1000
                    response.raise_for_status()
                    if index >= WARMUP:
                        times[variant].append(elapsed)
            blocks.append([quantiles(sample, n=100)[94] for sample in times])
    rules_p95, ledger_p95 = (median(block[index] for block in blocks) for index in (0, 1))
    return {
        "transport": "isolated-docker-network-http",
        "dataset_version": shadow["dataset_version"],
        "model_version": shadow["model_version"],
        "ranked_alerts": [cid for cid, row in shadow["cases"].items() if row["kind"] == "seed"],
        "rules_alerts": rule_ids,
        "rounds_ms": blocks,
        "requests_per_round_per_mode": REQUESTS,
        "warmup_per_round_per_mode": WARMUP,
        "p95_ms_rules": rules_p95,
        "p95_ms_ledgersage": ledger_p95,
        "overhead_percent": (ledger_p95 / rules_p95 - 1) * 100,
        "within_10_percent": ledger_p95 <= 1.10 * rules_p95,
        "api_rules_order_unchanged": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rules-url", default="http://rules:8080")
    parser.add_argument("--scoped-url", default="http://scoped:8080")
    parser.add_argument("--shadow-report", type=Path, default=Path("/input/shadow.json"))
    args = parser.parse_args()
    shadow_report = json.loads(args.shadow_report.read_text(encoding="utf-8"))
    result = measure(args.rules_url, args.scoped_url, shadow_report)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["within_10_percent"] else 2)
