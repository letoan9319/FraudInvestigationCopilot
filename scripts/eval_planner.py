"""Evaluate the Vietnamese investigation planner on held-out investigator prompts."""

import argparse
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path

from apps.api.app.ai.budget import Budget
from apps.api.app.ai.planner import Clarify, resolve
from apps.api.app.ai.providers.deepseek import DeepSeekProvider
from apps.api.app.ai.providers.gemini import GeminiProvider
from apps.api.app.contracts import Ask
from apps.api.app.graph.store import load_seed
from scripts.seed_demo import DATA, build

PLAN_FIELDS = ("intent", "root_account_id", "window_hours", "max_hops", "include_shared_devices")


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 3)


def evaluate(mode: str, dataset: Path, prompts_path: Path) -> dict:
    cases_path = dataset
    temp_dir = None
    try:
        if not cases_path.is_file():
            temp_dir = tempfile.TemporaryDirectory()
            cases_path = Path(temp_dir.name) / "demo.sqlite"
            build(cases_path)
        _, cases = load_seed(cases_path)
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    prompts = json.loads(prompts_path.read_text(encoding="utf-8"))
    gemini = GeminiProvider.from_env() if mode == "live" else None
    deepseek = DeepSeekProvider.from_env() if mode == "live" else None
    budget = Budget(rpm_per_session=100, daily_quota=1000)

    latencies_ms: list[float] = []
    field_hits = {"action": 0, **{f: 0 for f in PLAN_FIELDS}}
    field_totals = {"action": 0, **{f: 0 for f in PLAN_FIELDS}}
    details: list[dict] = []
    passed = 0

    for item in prompts:
        case = cases[item["case_id"]]
        expected = item["expected"]
        ask = Ask(alert_id=case.id, snapshot_revision="eval", prompt=item["prompt"])
        started = time.perf_counter()
        try:
            plan, source = resolve(
                case,
                ask,
                sid="eval-runner",
                budget=budget,
                gemini=gemini,
                deepseek=deepseek,
            )
            actual = {"action": "plan", **plan.model_dump()}
        except Clarify as exc:
            actual = {"action": "clarify", "clarify_message": str(exc)}
            source = "clarify"
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        latencies_ms.append(elapsed_ms)

        field_totals["action"] += 1
        action_ok = actual["action"] == expected["action"]
        if action_ok:
            field_hits["action"] += 1

        ok = action_ok
        if expected["action"] == "plan":
            for field in PLAN_FIELDS:
                field_totals[field] += 1
                if actual.get(field) == expected[field]:
                    field_hits[field] += 1
                else:
                    ok = False

        if ok:
            passed += 1
        details.append(
            {
                "id": item["id"],
                "case_id": item["case_id"],
                "passed": ok,
                "source": source,
                "latency_ms": elapsed_ms,
                "expected": expected,
                "actual": actual,
            }
        )

    total = len(prompts)
    field_breakdown = {
        field: {
            "passed": field_hits[field],
            "total": field_totals[field],
            "accuracy": round(field_hits[field] / field_totals[field], 4) if field_totals[field] else 1.0,
        }
        for field in field_totals
    }
    return {
        "mode": mode,
        "passed": passed,
        "total": total,
        "accuracy": round(passed / total, 4) if total else 0.0,
        "p50_ms": _percentile(latencies_ms, 50),
        "p95_ms": _percentile(latencies_ms, 95),
        "field_breakdown": field_breakdown,
        "results": details,
    }


def _print_summary(report: dict) -> None:
    print(f"Planner Evaluation ({report['mode']} mode)")
    print("-" * 64)
    print(
        f"{'ID':<5} {'Case':<5} {'Status':<7} {'Source':<13} {'Latency(ms)':>11}  Summary"
    )
    print("-" * 64)
    for row in report["results"]:
        status = "PASS" if row["passed"] else "FAIL"
        actual = row["actual"]
        desc = (
            f"{actual.get('intent')} root={actual.get('root_account_id')} "
            f"w={actual.get('window_hours')}h h={actual.get('max_hops')} "
            f"dev={actual.get('include_shared_devices')}"
            if actual["action"] == "plan"
            else "clarify"
        )
        print(
            f"{row['id']:<5} {row['case_id']:<5} {status:<7} {row['source']:<13} "
            f"{row['latency_ms']:>11.3f}  {desc}"
        )
    print("-" * 64)
    print(
        f"Score: {report['passed']}/{report['total']} ({report['accuracy'] * 100:.1f}%) | "
        f"p50={report['p50_ms']:.3f}ms | p95={report['p95_ms']:.3f}ms"
    )
    print("Field breakdown:")
    for field, stats in report["field_breakdown"].items():
        print(f"  - {field:<23}: {stats['passed']}/{stats['total']} ({stats['accuracy'] * 100:.1f}%)")
    print()
    print(json.dumps(report, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    has_live_keys = bool(os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("DEEPSEEK_API_KEY", "").strip())
    default_mode = "live" if has_live_keys else "template"

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["template", "live"], default=default_mode)
    parser.add_argument("--dataset", type=Path, default=DATA / "demo.sqlite")
    parser.add_argument("--prompts", type=Path, default=DATA / "eval_prompts_vi.json")
    parser.add_argument("--min-pass", type=int, default=18)
    args = parser.parse_args(argv)

    report = evaluate(args.mode, args.dataset, args.prompts)
    _print_summary(report)
    if report["passed"] < args.min_pass:
        print(
            f"ERROR: Passed {report['passed']}/{report['total']} prompts, below minimum {args.min_pass}.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
