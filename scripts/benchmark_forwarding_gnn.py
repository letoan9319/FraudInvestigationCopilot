"""Compare receive-to-forward timing features across grouped synthetic queues."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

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
from scripts.benchmark_gnn import (
    FEATURE_COUNT,
    CaseGNN,
    fit_gnn,
    predict,
    ranking_metrics,
    write_json,
)
from scripts.forwarding_cases import PROTOCOL, RankedCase, generate_split
from scripts.forwarding_features import CONTEXT_FEATURES, DELAY_FEATURES, inputs

BASELINES = ("rules", "logistic_delay", "lightgbm", "lightgbm_delay", "lightgbm_delay_amount", "graphsage")
CONTROLS = ("wifi", "refund", "payroll", "merchant")
TRAINING_SEED = 712220
GRAPH_MODELS = ("graphsage", "graphsage_delay", "graphsage_delay_amount", "graphsage_targeted")


class RecipientSAGE(CaseGNN):
    """Keep a readout for immediate recipients, including localized motif signals."""

    def __init__(self, width: int = 24):
        super().__init__(width, FEATURE_COUNT + DELAY_FEATURES + CONTEXT_FEATURES)
        self.local = nn.Sequential(nn.Linear(width + DELAY_FEATURES + CONTEXT_FEATURES, width), nn.ReLU())
        self.rank[0] = nn.Linear(width * 4, width)

    def forward(self, graph):
        states = self.embeddings(graph)
        accounts = graph["account"]
        root = states[accounts.is_root]
        selected = accounts.is_recipient
        local = self.local(torch.cat((states[selected], accounts.x[selected, FEATURE_COUNT:]), dim=1))
        recipients = accounts.batch[selected]
        return self.rank(torch.cat((
            root, global_mean_pool(states, accounts.batch),
            global_mean_pool(local, recipients, size=len(root)),
            global_max_pool(local, recipients, size=len(root)),
        ), dim=1)).flatten()


def prepare(rows: list[RankedCase]):
    result = defaultdict(list)
    for row in rows:
        graph, augmented, targeted, table, delay = inputs(row.case)
        graph.y = augmented.y = targeted.y = torch.tensor([row.label], dtype=torch.float32)
        timing = augmented.clone()
        timing["account"].x[:, -1] = 0  # Isolate timing from transfer ratio.
        result["graphsage"].append(graph)
        result["graphsage_delay"].append(timing)
        result["graphsage_delay_amount"].append(augmented)
        result["graphsage_targeted"].append(targeted)
        result["table"].append(table)
        result["table_delay"].append(table + [value for index, value in enumerate(delay)
                                              if index % DELAY_FEATURES != DELAY_FEATURES - 1])
        result["table_delay_amount"].append(table + delay)
    return result


def queues(rows: list[RankedCase]) -> dict[str, list[int]]:
    groups = defaultdict(list)
    for index, row in enumerate(rows):
        groups[row.queue].append(index)
    return groups


def queue_metrics(rows, scores, groups) -> dict:
    by_queue = {}
    for name, indices in groups.items():
        order = sorted(indices, key=lambda i: (-scores[i], -rows[i].case.as_of.timestamp(), rows[i].case.id))[:10]
        by_queue[name] = {
            "family": rows[indices[0]].family,
            "correct_at_10": sum(rows[i].label for i in order),
            "controls": {case: sum(rows[i].control == case for i in order) for case in CONTROLS},
        }
    return {
        "pr_auc": ranking_metrics(rows, scores)["pr_auc"],
        "precision_at_10": mean(queue["correct_at_10"] / 10 for queue in by_queue.values()),
        "controls_in_top_10": {case: sum(queue["controls"][case] for queue in by_queue.values()) for case in CONTROLS},
        "queues": by_queue,
    }


def fit_tables(train, validation, rows, groups):
    labels = [row.label for row in rows["train"]]
    fitted = {}
    for suffix in ("", "_delay", "_delay_amount"):
        key = f"table{suffix}"
        best = -1.0
        for iterations, leaves in ((80, 7), (160, 7), (160, 15)):
            model = LGBMClassifier(n_estimators=iterations, learning_rate=0.05, num_leaves=leaves,
                                   min_child_samples=16, reg_lambda=1.0, verbosity=-1,
                                   n_jobs=2, random_state=TRAINING_SEED)
            model.fit(np.asarray(train[key]), labels)
            current = queue_metrics(rows["validation"], model.booster_.predict(np.asarray(validation[key])), groups)
            if current["pr_auc"] > best:
                best = current["pr_auc"]
                fitted[f"lightgbm{suffix}"] = (key, model.booster_.predict)
    logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    logistic.fit(train["table_delay"], labels)
    fitted["logistic_delay"] = ("table_delay", lambda data: logistic.predict_proba(data)[:, 1])
    return fitted


def score(rows, data, tables, graphs) -> dict[str, np.ndarray]:
    result = {"rules": np.array([summary(row.case).score for row in rows], dtype=float)}
    for name, (key, predict_table) in tables.items():
        result[name] = np.asarray(predict_table(np.asarray(data[key])))
    for name, model in graphs.items():
        result[name] = np.asarray(predict(model, data[name]))
    return result


def choose(validation, rows, groups):
    metrics = {name: queue_metrics(rows, scores, groups) for name, scores in validation.items()}
    baseline = max(BASELINES, key=lambda name: (metrics[name]["pr_auc"], metrics[name]["precision_at_10"]))
    candidates = {}
    for graph in GRAPH_MODELS[1:]:
        for tree in ("lightgbm_delay", "lightgbm_delay_amount", "logistic_delay"):
            for weight in (0.15, 0.35, 0.5, 0.75, 1.0):
                scores = weight * validation[graph] + (1 - weight) * validation[tree]
                candidates[(graph, tree, weight)] = queue_metrics(rows, scores, groups)
    viable = [(spec, item) for spec, item in candidates.items()
              if item["precision_at_10"] >= metrics[baseline]["precision_at_10"]
              and sum(item["controls_in_top_10"].values()) <= sum(metrics[baseline]["controls_in_top_10"].values())]
    winner, result = max(viable or candidates.items(),
                         key=lambda pair: (pair[1]["pr_auc"], pair[1]["precision_at_10"]))
    return baseline, winner, metrics, result


def paired_intervals(rows, scores, baseline, groups):
    rng = np.random.default_rng(481720)
    y = np.array([row.label for row in rows])
    from sklearn.metrics import auc, precision_recall_curve

    def pr(indices, predicted):
        precision, recall, _ = precision_recall_curve(y[indices], predicted[indices])
        return auc(recall, precision)

    by_queue = list(groups.values())
    first = queue_metrics(rows, scores, groups)["queues"]
    second = queue_metrics(rows, baseline, groups)["queues"]
    top_deltas = np.array([(first[name]["correct_at_10"] - second[name]["correct_at_10"]) / 10 for name in groups])
    deltas = []
    for selection in rng.integers(0, len(groups), size=(2000, len(groups))):
        indices = np.concatenate([by_queue[i] for i in selection])
        deltas.append((pr(indices, scores) - pr(indices, baseline), top_deltas[selection].mean()))
    bounds = np.quantile(deltas, [0.025, 0.975], axis=0)
    return bounds[:, 0].tolist(), bounds[:, 1].tolist()


def test_gates(rows, predictions, baseline, groups, metrics):
    candidate, reference, rules = (metrics[name] for name in ("candidate", baseline, "rules"))
    pr_ci, top_ci = paired_intervals(rows, predictions["candidate"], predictions[baseline], groups)
    return {
        "pr_auc_delta_ci95": pr_ci,
        "precision_at_10_delta_ci95": top_ci,
        "checks": {
            "pr_auc_gain_at_least_0_02": candidate["pr_auc"] - reference["pr_auc"] >= 0.02,
            "pr_auc_ci_lower_above_zero": pr_ci[0] > 0,
            "precision_at_10_at_least_baseline": candidate["precision_at_10"] >= reference["precision_at_10"],
            "precision_at_10_ci_lower_at_least_minus_0_05": top_ci[0] >= -0.05,
            "at_least_rules": all(candidate[metric] >= rules[metric] for metric in ("pr_auc", "precision_at_10")),
            "no_more_controls": sum(candidate["controls_in_top_10"].values()) <=
            sum(reference["controls_in_top_10"].values()),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--final", action="store_true", help="Open the frozen test after choosing on validation.")
    parser.add_argument("--lock", type=Path, help="Validation report that fixes the final candidate and baseline.")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.final and not args.lock:
        parser.error("--final requires a validation-only --lock report")
    torch.set_num_threads(2)
    rows = {split: generate_split(split) for split in ("train", "validation")}
    train, validation = (prepare(rows[split]) for split in rows)
    for attribute in ("family", "queue"):
        assert not {getattr(row, attribute) for row in rows["train"]} & {
            getattr(row, attribute) for row in rows["validation"]}
    groups = queues(rows["validation"])
    tables = fit_tables(train, validation, rows, groups)
    graphs, epochs = {}, {}
    for name in GRAPH_MODELS:
        torch.manual_seed(TRAINING_SEED)
        count = FEATURE_COUNT if name == "graphsage" else FEATURE_COUNT + DELAY_FEATURES
        model = RecipientSAGE() if name == "graphsage_targeted" else CaseGNN(feature_count=count)
        epochs[name] = fit_gnn(model, train[name], validation[name], rows["validation"], epochs=20)
        graphs[name] = model
        print(f"Trained {name} (epoch {epochs[name]})", flush=True)
    predictions = score(rows["validation"], validation, tables, graphs)
    baseline, winner, metrics, candidate = choose(predictions, rows["validation"], groups)
    report = {
        "protocol": PROTOCOL, "synthetic": True, "training_seed": TRAINING_SEED, "selected_epochs": epochs,
        "versions": {"torch": torch.__version__, "torch_geometric": torch_geometric.__version__,
                     "scikit_learn": sklearn.__version__, "numpy": np.__version__},
        "baseline": baseline, "candidate": {"graph": winner[0], "tabular": winner[1], "graph_weight": winner[2]},
        "validation": {**metrics, "candidate": candidate},
    }
    if args.final:
        lock = json.loads(args.lock.read_text(encoding="utf-8"))
        if "test" in lock or any(lock.get(key) != report[key]
                                  for key in ("protocol", "training_seed", "selected_epochs", "baseline", "candidate")):
            raise ValueError("The frozen selection does not match the validation-only report")
        rows["test"] = generate_split("test")
        for split in ("train", "validation"):
            assert max(row.case.as_of for row in rows[split]) < min(row.case.as_of for row in rows["test"])
            for attribute in ("family", "queue"):
                assert not {getattr(row, attribute) for row in rows[split]} & {
                    getattr(row, attribute) for row in rows["test"]}
        groups = queues(rows["test"])
        predictions = score(rows["test"], prepare(rows["test"]), tables, graphs)
        graph, table, weight = winner
        predictions["candidate"] = weight * predictions[graph] + (1 - weight) * predictions[table]
        report["test"] = {name: queue_metrics(rows["test"], values, groups) for name, values in predictions.items()}
        report["gates"] = test_gates(rows["test"], predictions, baseline, groups, report["test"])
        report["passes_offline_quality"] = all(report["gates"]["checks"].values())
    report["splits"] = {split: {"cases": len(items), "positives": sum(row.label for row in items),
                               "families": sorted({row.family for row in items}), "queues": len(queues(items))}
                        for split, items in rows.items()}
    if args.report:
        write_json(args.report, report)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
