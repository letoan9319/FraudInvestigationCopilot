"""Development-only selection of a conservative graph correction, with a fresh holdout."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch

from apps.api.app.graph.neo4j_store import load_neo4j_seed
from scripts.benchmark_forwarding_gnn import (
    TRAINING_SEED,
    RecipientSAGE,
    fit_tables,
    prepare,
    queue_metrics,
    queues,
    score,
    test_gates,
)
from scripts.benchmark_gnn import fit_gnn, predict, write_json
from scripts.forwarding_cases import RankedCase, generate_split

BASELINE = "logistic_delay"  # Frozen strongest baseline from the first development round.
PROTOCOL = "forwarding-queues-v2"
SEEDS = (TRAINING_SEED, TRAINING_SEED + 1)


def ordinary_payment_guard(rows):
    """Use observed transaction channels to limit changes around common benign flows."""
    return np.array([
        0.25 if any(event.kind == "transaction" and event.status == "COMPLETED"
                    and event.channel in {"PAYROLL", "REFUND"} for event in row.case.events)
        else 1.0 for row in rows
    ])


def corrected(baseline, graph, weight, guard):
    # Operate on probability deltas to leave the baseline in place where
    # observed context reduces trust in the graph correction.
    return baseline + (weight * guard) * (graph - baseline)


def family_hits(metrics):
    result = defaultdict(int)
    for queue in metrics["queues"].values():
        result[queue["family"]] += queue["correct_at_10"]
    return result


def search(rows, scores, graph_scores, groups):
    baseline = queue_metrics(rows, scores, groups)
    baseline_families = family_hits(baseline)
    payment_guard = ordinary_payment_guard(rows)
    alternatives = []
    for name, graph_score in graph_scores.items():
        for guarded, guard in ((False, 1.0), (True, payment_guard)):
            for weight in (0.10, 0.20, 0.35, 0.50, 0.65, 0.85, 1.0):
                metrics = queue_metrics(rows, corrected(scores, graph_score, weight, guard), groups)
                delta = metrics["pr_auc"] - baseline["pr_auc"]
                top_gain = metrics["precision_at_10"] - baseline["precision_at_10"]
                controls = sum(metrics["controls_in_top_10"].values())
                family_changes = {name: hits - baseline_families[name]
                                  for name, hits in family_hits(metrics).items()}
                alternatives.append({
                    "graph": name, "weight": weight, "guarded": guarded,
                    "pr_auc_gain": delta, "precision_at_10_gain": top_gain,
                    "controls": controls, "family_top10_hits_change": family_changes,
                    "passes_screen": (
                        delta >= 0.02 and top_gain >= 0 and min(family_changes.values()) >= -2
                        and controls <= sum(baseline["controls_in_top_10"].values())
                    ),
                })
    return sorted(alternatives, key=lambda result: (
        result["passes_screen"], result["pr_auc_gain"], result["precision_at_10_gain"],
    ), reverse=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--lock", type=Path, help="Open fresh test only for a validation-qualified locked candidate.")
    parser.add_argument("--shadow-out", type=Path, help="Export Neo4j snapshot scores if the fresh test passes.")
    args = parser.parse_args()
    if args.shadow_out and not args.lock:
        parser.error("--shadow-out requires --lock")
    torch.set_num_threads(2)
    rows = {split: generate_split(split) for split in ("train", "validation")}
    train, validation = (prepare(rows[split]) for split in rows)
    groups = queues(rows["validation"])
    tables = fit_tables(train, validation, rows, groups)
    models, epochs = {}, {}
    for seed in SEEDS:
        torch.manual_seed(seed)
        model = RecipientSAGE()
        epochs[str(seed)] = fit_gnn(model, train["graphsage_targeted"], validation["graphsage_targeted"],
                                    rows["validation"], epochs=32)
        models[str(seed)] = model
        print(f"Trained RecipientSAGE seed {seed} (epoch {epochs[str(seed)]})", flush=True)

    def graph_predictions(data):
        scores = {name: np.asarray(predict(model, data["graphsage_targeted"])) for name, model in models.items()}
        return {**scores, "mean": np.mean(list(scores.values()), axis=0)}

    predicted = score(rows["validation"], validation, tables, {})
    alternatives = search(rows["validation"], predicted[BASELINE], graph_predictions(validation), groups)
    winner = alternatives[0]
    report = {
        "protocol": PROTOCOL, "baseline": BASELINE, "selected_epochs": epochs, "candidate": winner,
        "validation_baseline": queue_metrics(rows["validation"], predicted[BASELINE], groups),
        "validation_candidates": alternatives,
    }
    if args.lock:
        lock = json.loads(args.lock.read_text(encoding="utf-8"))
        if ("test" in lock or not winner["passes_screen"] or
                any(lock[key] != report[key] for key in ("protocol", "baseline", "selected_epochs", "candidate"))):
            raise ValueError("The candidate must match a qualified validation-only lock")
        test = generate_split("test_fresh")
        assert max(row.case.as_of for row in rows["validation"]) < min(row.case.as_of for row in test)
        assert not {row.family for row in test} & {row.family for items in rows.values() for row in items}
        data = prepare(test)
        groups = queues(test)
        report["test_split"] = {
            "cases": len(test), "positives": sum(row.label for row in test),
            "families": sorted({row.family for row in test}), "queues": len(groups),
        }
        predictions = score(test, data, tables, {})
        guard = ordinary_payment_guard(test) if winner["guarded"] else 1.0
        predictions["candidate"] = corrected(predictions[BASELINE], graph_predictions(data)[winner["graph"]],
                                             winner["weight"], guard)
        report["test"] = {name: queue_metrics(test, values, groups) for name, values in predictions.items()}
        report["gates"] = test_gates(test, predictions, BASELINE, groups, report["test"])
        report["passes_offline_quality"] = all(report["gates"]["checks"].values())
    if args.report:
        write_json(args.report, report)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    if args.shadow_out and report["passes_offline_quality"]:
        version, cases = load_neo4j_seed()
        alerts = [RankedCase(case, 0, "", "", None) for case in cases.values() if case.origin == "seed"]
        data = prepare(alerts)
        key, predict_baseline = tables[BASELINE]
        baseline_scores = predict_baseline(np.asarray(data[key]))
        guard = ordinary_payment_guard(alerts) if winner["guarded"] else 1.0
        values = corrected(baseline_scores, graph_predictions(data)[winner["graph"]], winner["weight"], guard)
        write_json(args.shadow_out, {
            "dataset_version": version,
            "model_version": f"{PROTOCOL}-guarded-{winner['graph']}",
            "scores": {row.case.id: round(float(value), 6) for row, value in zip(alerts, values, strict=True)},
        })


if __name__ == "__main__":
    main()
