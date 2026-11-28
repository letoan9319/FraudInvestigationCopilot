"""Evaluate the Vietnamese investigation planner on held-out investigator prompts."""

import argparse
import json
import math
import os
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

from apps.api.app.ai.budget import Budget, QuotaExceeded
from apps.api.app.ai.planner import Clarify, resolve
from apps.api.app.ai.providers.deepseek import DeepSeekProvider
from apps.api.app.ai.providers.gemini import GeminiProvider
from apps.api.app.contracts import Ask
from apps.api.app.graph.analysis import execute
from apps.api.app.graph.store import load_seed
from scripts.seed_demo import DATA, build

PLAN_FIELDS = ("intent", "root_account_id", "window_hours", "max_hops", "include_shared_devices")


class EvaluationConfigError(ValueError):
    """The requested evaluation cannot run with the selected providers."""


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 3)


def evaluate(mode: str, dataset: Path, prompts_path: Path, provider: str = "auto") -> dict:
    if provider != "auto" and mode != "live":
        raise EvaluationConfigError("--provider requires --mode live.")
    gemini = GeminiProvider.from_env() if mode == "live" and provider in ("auto", "gemini") else None
    deepseek = DeepSeekProvider.from_env() if mode == "live" and provider in ("auto", "deepseek") else None
    if mode == "live" and gemini is None and deepseek is None:
        key = {
            "auto": "GEMINI_API_KEY or DEEPSEEK_API_KEY",
            "gemini": "GEMINI_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
        }[provider]
        raise EvaluationConfigError(f"Live evaluation requires {key}.")

    cases_path = dataset
    temp_dir = None
    try:
        if not cases_path.is_file():
            temp_dir = tempfile.TemporaryDirectory()
            cases_path = Path(temp_dir.name) / "demo.sqlite"
            build(cases_path)
        dataset_version, cases = load_seed(cases_path)
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    prompts = json.loads(prompts_path.read_text(encoding="utf-8"))
    budget = Budget(rpm_per_session=100, daily_quota=1000)

    latencies_ms: list[float] = []
    field_hits = dict.fromkeys(("action", *PLAN_FIELDS, "evidence_ids"), 0)
    field_totals = field_hits.copy()
    source_latencies: dict[str, list[float]] = defaultdict(list)
    source_passes: Counter[str] = Counter()
    details: list[dict] = []
    passed = 0
    verified_live_plans = 0

    for item in prompts:
        case = cases[item["case_id"]]
        expected = item["expected"]
        ask = Ask(alert_id=case.id, snapshot_revision="eval", prompt=item["prompt"])
        attempts: list[str] = []
        plan = None
        started = time.perf_counter()
        try:
            plan, source = resolve(
                case,
                ask,
                sid="eval-runner",
                budget=budget,
                gemini=gemini,
                deepseek=deepseek,
                provider_attempts=attempts,
            )
            actual = {"action": "plan", **plan.model_dump()}
        except Clarify as exc:
            source = exc.source
            action = "unavailable" if source == "unavailable" else "clarify"
            actual = {"action": action, "clarify_message": str(exc)}
        except QuotaExceeded:
            source = "quota"
            actual = {"action": "quota_exceeded"}
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
        latencies_ms.append(elapsed_ms)
        source_latencies[source].append(elapsed_ms)

        fields = ["action"]
        if expected["action"] == "plan":
            fields.extend(PLAN_FIELDS)
            if "evidence_ids" in expected:
                fields.append("evidence_ids")
                if plan is not None:
                    view = execute(case, plan, ask.snapshot_revision)
                    actual["evidence_ids"] = [event.id for event in view.evidence]

        ok = True
        for field in fields:
            field_totals[field] += 1
            if actual.get(field) == expected[field]:
                field_hits[field] += 1
            else:
                ok = False

        if ok:
            passed += 1
            source_passes[source] += 1
            if source in ("gemini", "deepseek") and actual.get("evidence_ids"):
                verified_live_plans += 1
        details.append(
            {
                "id": item["id"],
                "case_id": item["case_id"],
                "passed": ok,
                "source": source,
                "provider_attempts": attempts,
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
            "accuracy": round(field_hits[field] / field_totals[field], 4) if field_totals[field] else None,
        }
        for field in field_totals
    }
    return {
        "mode": mode,
        "dataset_version": dataset_version,
        "models": {
            name: adapter.model
            for name, adapter in (("gemini", gemini), ("deepseek", deepseek))
            if adapter is not None
        },
        "verified_live_plans": verified_live_plans,
        "by_source": {
            name: {
                "total": len(times),
                "passed": source_passes[name],
                "p50_ms": _percentile(times, 50),
                "p95_ms": _percentile(times, 95),
            }
            for name, times in source_latencies.items()
        },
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
            else actual["action"]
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
        accuracy = "n/a" if stats["accuracy"] is None else f"{stats['accuracy']:.1%}"
        print(f"  - {field:<23}: {stats['passed']}/{stats['total']} ({accuracy})")
    print("Results by source:")
    for name, stats in report["by_source"].items():
        print(f"  - {name}: {stats['passed']}/{stats['total']} (p50={stats['p50_ms']}ms, p95={stats['p95_ms']}ms)")
    if report["mode"] == "live":
        print(f"Correct provider plans with verified evidence: {report['verified_live_plans']}")
    print()
    print(json.dumps(report, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    has_live_keys = bool(os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("DEEPSEEK_API_KEY", "").strip())
    default_mode = "live" if has_live_keys else "template"

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["template", "live"], default=default_mode)
    parser.add_argument(
        "--provider", choices=["auto", "gemini", "deepseek"], default="auto",
        help="In live mode, use the fallback chain or evaluate one provider in isolation.",
    )
    parser.add_argument("--json", action="store_true", help="Print only the JSON report to stdout.")
    parser.add_argument("--dataset", type=Path, default=DATA / "demo.sqlite")
    parser.add_argument("--prompts", type=Path, default=DATA / "eval_prompts_vi.json")
    parser.add_argument("--min-pass", type=int, default=18)
    args = parser.parse_args(argv)

    try:
        report = evaluate(args.mode, args.dataset, args.prompts, args.provider)
    except EvaluationConfigError as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print_summary(report)
    if args.mode == "live" and report["verified_live_plans"] == 0:
        print("ERROR: No provider returned a correct plan with matching nonempty evidence IDs.", file=sys.stderr)
        return 1
    if report["passed"] < args.min_pass:
        print(
            f"ERROR: Passed {report['passed']}/{report['total']} prompts, below minimum {args.min_pass}.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
