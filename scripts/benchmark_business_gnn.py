"""Development and frozen-test ranking on synthetic payroll/refund ledgers."""

import argparse
import json
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import lightgbm
import numpy as np
import sklearn
import torch
import torch_geometric
from lightgbm import LGBMClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from torch import nn
from torch_geometric.nn import global_max_pool, global_mean_pool

from apps.api.app.graph.analysis import summary
from apps.api.app.graph.neo4j_store import load_neo4j_seed
from scripts.benchmark_forwarding_gnn import (
    RecipientSAGE,
    queue_metrics,
    queues,
    test_gates,
)
from scripts.benchmark_gnn import (
    FEATURE_COUNT,
    CaseGNN,
    fit_gnn,
    predict,
    ranking_metrics,
    write_json,
)
from scripts.forwarding_cases import RankedCase
from scripts.forwarding_features import CONTEXT_FEATURES, DELAY_FEATURES
from scripts.payroll_refund_cases import PROTOCOL, generate_business_split
from scripts.payroll_refund_features import (
    LEDGER_WIDTH,
    PURCHASE_CHANNELS,
    ledger_inputs,
)

SEED = 931814
PRIOR_WIDTH = FEATURE_COUNT + DELAY_FEATURES + CONTEXT_FEATURES
FULL_WIDTH = PRIOR_WIDTH + LEDGER_WIDTH
GRAPH_MODELS = ("graphsage", "recipient_sage", "history_sage", "ledger_sage")
TABULAR = ("lightgbm", "lightgbm_history", "logistic_history")
BASELINES = ("rules", *TABULAR, *GRAPH_MODELS[:2])


class LedgerSAGE(CaseGNN):
    """Pool current beneficiaries and post-payment destinations separately."""

    def __init__(self, width: int = 24):
        super().__init__(width, FULL_WIDTH)
        self.local = nn.Sequential(nn.Linear(width + LEDGER_WIDTH, width), nn.ReLU())
        self.rank[0] = nn.Linear(width * 5, width)

    def forward(self, graph):
        accounts = graph["account"]
        states = self.embeddings(graph)
        root = states[accounts.is_root]
        selected = accounts.is_current_beneficiary
        users = accounts.batch[selected]
        local = self.local(torch.cat((states[selected], accounts.x[selected, PRIOR_WIDTH:]), dim=1))
        sinks = accounts.is_continuation
        return self.rank(torch.cat((
            root, global_mean_pool(states, accounts.batch),
            global_mean_pool(local, users, size=len(root)),
            global_max_pool(local, users, size=len(root)),
            global_max_pool(states[sinks], accounts.batch[sinks], size=len(root)),
        ), dim=1)).flatten()


def prepare(rows):
    features = defaultdict(list)
    for row in rows:
        graph, prior, enriched, table, history = ledger_inputs(row.case)
        graph.y = prior.y = enriched.y = torch.tensor([row.label], dtype=torch.float32)
        features["graphsage"].append(graph)
        features["recipient_sage"].append(prior)
        features["history_sage"].append(enriched)
        features["ledger_sage"].append(enriched)
        features["lightgbm"].append(table)
        features["lightgbm_history"].append(history)
        features["logistic_history"].append(history)
    return features


def fit_tables(rows, train, validation, groups):
    models = {}
    labels = [row.label for row in rows["train"]]
    for key in TABULAR:
        best = -1.0
        options = (
            [make_pipeline(StandardScaler(), LogisticRegression(C=value, max_iter=1000)) for value in (0.02, 0.1, 1.0)]
            if key == "logistic_history" else [
                LGBMClassifier(n_estimators=trees, learning_rate=0.05, num_leaves=leaves, min_child_samples=18,
                               reg_lambda=1.0, verbosity=-1, n_jobs=2, random_state=SEED)
                for trees, leaves in ((80, 7), (160, 7), (160, 15))
            ]
        )
        for model in options:
            model.fit(np.asarray(train[key]), labels)
            score = (model.booster_.predict if key.startswith("lightgbm")
                     else lambda data, learner=model: learner.predict_proba(data)[:, 1])
            value = queue_metrics(rows["validation"], score(np.asarray(validation[key])), groups)["pr_auc"]
            if value > best:
                models[key], best = score, value
    return models


def rank(rows, features, tables, graphs):
    return {
        "rules": np.asarray([summary(row.case).score for row in rows]),
        **{name: score(np.asarray(features[name])) for name, score in tables.items()},
        **{name: np.asarray(predict(model, features[name])) for name, model in graphs.items()},
    }


def combine(spec, scores):
    graph, tabular, weight = spec
    return weight * scores[graph] + (1 - weight) * scores[tabular]


def controls(metrics):
    return sum(metrics["controls_in_top_10"].values())


def cohort_results(rows, scores):
    groups = defaultdict(list)
    for index, row in enumerate(rows):
        channel = "payroll" if any(
            event.kind == "transaction" and event.source == row.case.root and event.channel == "PAYROLL"
            for event in row.case.events
        ) else "refund"
        groups[channel].append(index)
    return {
        cohort: {
            "cases": len(indices), "positives": sum(rows[i].label for i in indices),
            "pr_auc": {name: ranking_metrics([rows[i] for i in indices], values[indices])["pr_auc"]
                       for name, values in scores.items()},
        }
        for cohort, indices in groups.items()
    }


def select(rows, predictions, groups):
    metrics = {name: queue_metrics(rows, value, groups) for name, value in predictions.items()}
    base = max(BASELINES, key=lambda name: metrics[name]["pr_auc"])
    reference = metrics[base]
    options = {}
    for graph in GRAPH_MODELS[2:]:
        for table in TABULAR[1:]:
            for weight in (0.2, 0.4, 0.6, 0.8, 1.0):
                spec = (graph, table, weight)
                value = queue_metrics(rows, combine(spec, predictions), groups)
                options[spec] = value
    valid = [(spec, value) for spec, value in options.items()
             if value["precision_at_10"] >= reference["precision_at_10"] and controls(value) <= controls(reference)]
    spec, result = max(valid or options.items(), key=lambda item: item[1]["pr_auc"])
    return base, spec, {**metrics, "candidate": result}


def run_shadow(candidate, tables, graphs):
    version, cases = load_neo4j_seed()
    selected, details = [], {}
    for case in cases.values():
        cutoff = case.as_of - timedelta(hours=24)
        completed = [e for e in case.events_in_window(case.as_of - timedelta(days=35), case.as_of)
                     if e.kind == "transaction" and e.status == "COMPLETED" and e.source != e.target]
        prior = [e for e in completed if e.ts < cutoff]
        current = [e for e in completed if e.ts >= cutoff and e.source == case.root]
        historical_payers = {e.source for e in prior if e.target == case.root and e.channel in PURCHASE_CHANNELS}
        historical_workers = {e.target for e in prior if e.source == case.root and e.channel == "PAYROLL"}
        supported = [e for e in current if (e.channel == "PAYROLL" and e.target in historical_workers)
                     or (e.channel == "REFUND" and e.target in historical_payers)]
        if not supported:
            continue
        selected.append(RankedCase(case, 0, "", "", None))
        details[case.id] = {
            "kind": case.origin, "as_of": case.as_of.isoformat(),
            "channels_with_linked_history": sorted({e.channel for e in supported}),
            "payouts_with_linked_history": [e.id for e in supported],
            "observed_transaction_count_35d": len(completed),
        }
    if not selected:
        raise ValueError("The active Neo4j snapshot has no cases with supported historical context")
    scores = rank(selected, prepare(selected), tables, graphs)
    predictions = combine(candidate, scores)
    for i, row in enumerate(selected):
        details[row.case.id].update(
            rules_score=int(scores["rules"][i]),
            lightgbm_history_score=round(float(scores["lightgbm_history"][i]), 6),
            ledgersage_score=round(float(scores["ledger_sage"][i]), 6),
            shadow_score=round(float(predictions[i]), 6),
        )
    return {
        "dataset_version": version, "model_version": model_version(candidate),
        "mode": "offline-shadow", "cases": details,
        "alerts_outside_scope": [cid for cid, case in cases.items() if case.origin == "seed" and cid not in details],
    }


def model_version(candidate):
    return f"{PROTOCOL}-{candidate[0]}-{candidate[2]:g}-{SEED}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, help="Open frozen test only with a matching validation report.")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--shadow-out", type=Path, help="Export a Neo4j score artifact only if offline gates pass.")
    parser.add_argument("--shadow-report", type=Path, help="Evaluate in-scope Neo4j cases without an API score artifact.")
    args = parser.parse_args()
    if (args.shadow_out or args.shadow_report) and not args.lock:
        parser.error("Neo4j shadow scoring requires --lock")
    torch.set_num_threads(2)
    rows = {stage: generate_business_split(stage) for stage in ("train", "validation")}
    train, validation = (prepare(rows[stage]) for stage in rows)
    groups = queues(rows["validation"])
    tables = fit_tables(rows, train, validation, groups)
    graphs, epochs = {}, {}
    for name, factory, maximum in (
        ("graphsage", CaseGNN, 16), ("recipient_sage", RecipientSAGE, 20),
        ("history_sage", lambda: CaseGNN(feature_count=FULL_WIDTH), 24), ("ledger_sage", LedgerSAGE, 24),
    ):
        torch.manual_seed(SEED)
        model = factory()
        epochs[name] = fit_gnn(model, train[name], validation[name], rows["validation"], epochs=maximum)
        graphs[name] = model
        print(f"Trained {name}, epoch {epochs[name]}", flush=True)
    predictions = rank(rows["validation"], validation, tables, graphs)
    base, candidate, metrics = select(rows["validation"], predictions, groups)
    report = {
        "protocol": PROTOCOL, "seed": SEED, "synthetic": True,
        "versions": {"torch": torch.__version__, "torch_geometric": torch_geometric.__version__,
                     "lightgbm": lightgbm.__version__, "scikit_learn": sklearn.__version__, "numpy": np.__version__},
        "baseline": base, "candidate": list(candidate), "epochs": epochs, "validation": metrics,
    }
    if args.lock:
        lock = json.loads(args.lock.read_text(encoding="utf-8"))
        if "test" in lock or any(lock[key] != report[key]
                                 for key in ("protocol", "seed", "epochs", "baseline", "candidate", "versions")):
            raise ValueError("The selected benchmark does not match the validation lock")
        rows["test"] = generate_business_split("test")
        for before, after in zip(rows.values(), list(rows.values())[1:]):
            assert max(row.case.as_of for row in before) < min(row.case.as_of for row in after)
            assert not {row.family for row in before} & {row.family for row in after}
        predictions = rank(rows["test"], prepare(rows["test"]), tables, graphs)
        predictions["candidate"] = combine(candidate, predictions)
        groups = queues(rows["test"])
        report["test"] = {name: queue_metrics(rows["test"], score, groups) for name, score in predictions.items()}
        report["cohorts"] = cohort_results(rows["test"], predictions)
        report["gates"] = test_gates(rows["test"], predictions, base, groups, report["test"])
        report["passes_offline_quality"] = all(report["gates"]["checks"].values())
    report["splits"] = {
        stage: {"cases": len(items), "positive": sum(row.label for row in items),
                "families": sorted({row.family for row in items}), "queues": len(queues(items))}
        for stage, items in rows.items()
    }
    if args.report:
        write_json(args.report, report)
    else:
        print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    if args.shadow_out and report["passes_offline_quality"]:
        version, cases = load_neo4j_seed()
        alerts = [RankedCase(case, 0, "", "", None) for case in cases.values() if case.origin == "seed"]
        scores = combine(candidate, rank(alerts, prepare(alerts), tables, graphs))
        write_json(args.shadow_out, {
            "dataset_version": version, "model_version": model_version(candidate),
            "scores": {row.case.id: round(float(score), 6) for row, score in zip(alerts, scores, strict=True)},
        })
    if args.shadow_report:
        if not report["passes_offline_quality"]:
            raise ValueError("Shadow scoring requires all offline quality gates to pass")
        write_json(args.shadow_report, run_shadow(candidate, tables, graphs))


if __name__ == "__main__":
    main()
