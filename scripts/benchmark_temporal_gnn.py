"""Compare temporal edge ranking with rules, LightGBM and the original GraphSAGE."""

import argparse
import json
from pathlib import Path
from statistics import mean
from time import perf_counter

import lightgbm
import numpy as np
import sklearn
import torch
import torch_geometric
from lightgbm import LGBMClassifier
from torch import nn
from torch_geometric.loader import DataLoader
from torch_geometric.nn import HeteroConv, MessagePassing

from apps.api.app.graph.analysis import summary
from scripts.benchmark_gnn import (
    EDGE_FEATURE_COUNT,
    FEATURE_COUNT,
    NODE_TYPES,
    RELATIONS,
    CaseGNN,
    encode,
    fit_gnn,
    predict,
    ranking_metrics,
    reverse,
    split_rows,
    write_json,
)

SEEDS = (20261130, 20261131, 20261132)
RELATION_TYPES = tuple(edge for relation in RELATIONS.values() for edge in (relation, reverse(relation)))
METRICS = ("pr_auc", "precision_at_10", "public_wifi_controls_in_top_10")
BASELINES = ("rules", "lightgbm", "gnn_v1")


class EdgeMessage(MessagePassing):
    def __init__(self, width: int):
        super().__init__(aggr="mean")
        self.network = nn.Sequential(nn.Linear(width + EDGE_FEATURE_COUNT, width), nn.ReLU(), nn.Linear(width, width))

    def forward(self, x, edge_index, edge_attr):
        source, destination = x if isinstance(x, tuple) else (x, x)
        return self.propagate(edge_index, x=(source, destination), edge_attr=edge_attr,
                              size=(source.size(0), destination.size(0)))

    def message(self, x_j, edge_attr):
        return self.network(torch.cat((x_j, edge_attr), dim=1))


class TemporalCaseGNN(nn.Module):
    def __init__(self, case_feature_count: int, *, use_edge_attributes: bool = True, width: int = 24):
        super().__init__()
        self.use_edge_attributes = use_edge_attributes
        self.project = nn.ModuleDict({kind: nn.Linear(FEATURE_COUNT, width) for kind in NODE_TYPES})
        self.layers = nn.ModuleList([
            HeteroConv({relation: EdgeMessage(width) for relation in RELATION_TYPES}, aggr="sum")
            for _ in range(2)
        ])
        self.rank = nn.Sequential(
            nn.Linear(width + case_feature_count, width), nn.ReLU(), nn.Dropout(0.15), nn.Linear(width, 1),
        )

    def forward(self, graph):
        states = {kind: self.project[kind](features).relu() for kind, features in graph.x_dict.items()}
        attributes = graph.edge_attr_dict
        if not self.use_edge_attributes:
            attributes = {relation: torch.zeros_like(values) for relation, values in attributes.items()}
        for layer in self.layers:
            messages = layer(states, graph.edge_index_dict, edge_attr_dict=attributes)
            states = {kind: (features + messages[kind]).relu() for kind, features in states.items()}
        root = states["account"][graph["account"].is_root]
        return self.rank(torch.cat((root, graph.case_features), dim=1)).flatten()


def tabular_features(graph) -> list[float]:
    """Use fixed graph/window summaries for a competitive baseline."""
    values = graph.case_features.flatten().tolist()
    for relation in RELATIONS.values():
        attrs = graph[relation].edge_attr
        values.append(len(attrs))
        if len(attrs):
            values.extend(attrs.mean(dim=0).tolist())
            values.extend(attrs.amax(dim=0).tolist())
        else:
            values.extend([0.0] * (2 * EDGE_FEATURE_COUNT))
    return values


def fit_lightgbm(graphs, rows, seed):
    train = np.asarray([tabular_features(graph) for graph in graphs["train"]])
    validation = np.asarray([tabular_features(graph) for graph in graphs["validation"]])
    best_auc, selected = -1.0, None
    for iterations in (40, 80, 160):
        model = LGBMClassifier(
            n_estimators=iterations, learning_rate=0.05, num_leaves=7, min_child_samples=12,
            reg_lambda=1.0, random_state=seed, n_jobs=2, verbosity=-1,
        )
        model.fit(train, [row.label for row in rows["train"]])
        auc = ranking_metrics(rows["validation"], model.booster_.predict(validation))["pr_auc"]
        if auc > best_auc:
            best_auc, selected = auc, model
    return selected


@torch.inference_mode()
def local_forward_p95_ms(model, graphs) -> float:
    model.eval()
    batches = list(DataLoader(graphs, batch_size=1))
    for batch in batches[:5]:
        model(batch)
    timings = []
    for batch in batches:
        started = perf_counter()
        model(batch)
        timings.append((perf_counter() - started) * 1000)
    return round(float(np.percentile(timings, 95)), 3)


def acceptance(metrics: dict) -> dict:
    candidate = metrics["gnn_v2"]
    best_auc = max(metrics[name]["pr_auc"] for name in BASELINES)
    best_precision = max(metrics[name]["precision_at_10"] for name in BASELINES)
    return {
        "pr_auc_at_least_best_baseline": candidate["pr_auc"] >= best_auc - 1e-9,
        "precision_at_10_at_least_best_baseline": candidate["precision_at_10"] >= best_precision,
        "improves_a_ranking_metric": (
            candidate["pr_auc"] > best_auc + 1e-9
            or candidate["precision_at_10"] > best_precision
        ),
        "wifi_controls_no_more_than_best_baseline": candidate["public_wifi_controls_in_top_10"]
        <= min(metrics[name]["public_wifi_controls_in_top_10"] for name in BASELINES),
    }


def run(seed: int) -> dict:
    rows = split_rows(seed)
    old = {split: encode(items)[0] for split, items in rows.items()}
    temporal = {split: encode(items, edge_features=True)[0] for split, items in rows.items()}
    case_feature_count = temporal["train"][0].case_features.size(1)
    models = {}
    for name, model_type, datasets in (
        ("gnn_v1", CaseGNN, old),
        ("gnn_v2", lambda: TemporalCaseGNN(case_feature_count), temporal),
        ("gnn_v2_without_attributes", lambda: TemporalCaseGNN(case_feature_count, use_edge_attributes=False), temporal),
    ):
        torch.manual_seed(seed)
        model = model_type()
        epoch = fit_gnn(model, datasets["train"], datasets["validation"], rows["validation"])
        models[name] = (model, datasets["test"], epoch)

    test = rows["test"]
    lightgbm_model = fit_lightgbm(temporal, rows, seed)
    metrics = {
        "rules": ranking_metrics(test, [summary(row.case).score for row in test]),
        "lightgbm": {
            **ranking_metrics(test, lightgbm_model.booster_.predict(
                np.asarray([tabular_features(graph) for graph in temporal["test"]])
            )),
            "selected_iterations": lightgbm_model.n_estimators,
        },
    }
    for name, (model, graphs, epoch) in models.items():
        metrics[name] = {
            **ranking_metrics(test, predict(model, graphs)),
            "selected_epoch": epoch,
            "parameters": sum(parameter.numel() for parameter in model.parameters()),
            "cpu_forward_p95_ms": local_forward_p95_ms(model, graphs),
        }
    return {
        "seed": seed,
        "splits": {
            split: {"cases": len(items), "positive": sum(row.label for row in items),
                    "families": sorted({row.family for row in items})}
            for split, items in rows.items()
        },
        "test": metrics,
        "gates": acceptance(metrics),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=SEEDS)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    torch.set_num_threads(2)
    runs = [run(seed) for seed in args.seeds]
    report = {
        "data": "Synthetic. Seeds resample the same generator and held-out family.",
        "versions": {"torch": torch.__version__, "torch_geometric": torch_geometric.__version__,
                     "scikit_learn": sklearn.__version__, "lightgbm": lightgbm.__version__, "numpy": np.__version__},
        "mean_test": {
            name: {key: mean(result["test"][name][key] for result in runs) for key in METRICS}
            for name in runs[0]["test"]
        },
        "passes_synthetic_gates_in_all_runs": all(all(run["gates"].values()) for run in runs),
        "runs": runs,
    }
    if args.report:
        write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
