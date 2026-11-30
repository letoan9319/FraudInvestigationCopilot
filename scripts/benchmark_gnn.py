"""Train and evaluate an experimental GNN without changing the rules engine."""

import argparse
import json
from collections import Counter
from math import log1p
from pathlib import Path

import numpy as np
import sklearn
import torch
import torch_geometric
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import auc, precision_recall_curve
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from torch import nn
from torch.nn.functional import binary_cross_entropy_with_logits
from torch_geometric.data import HeteroData
from torch_geometric.loader import DataLoader
from torch_geometric.nn import HeteroConv, SAGEConv, global_mean_pool

from apps.api.app.graph.analysis import summary
from apps.api.app.graph.neo4j_store import load_neo4j_seed
from apps.api.app.graph.store import Case
from scripts.gnn_cases import EXPECTED_SIZES, Example, generate, neighborhood

NODE_TYPES = ("account", "device", "ip")
RELATIONS = {
    "transaction": ("account", "pays", "account"),
    "device_event": ("account", "uses", "device"),
    "ip_event": ("account", "accesses", "ip"),
}
FEATURE_COUNT = 8
CHANNELS = ("TRANSFER", "PAYROLL", "REFUND")
EDGE_FEATURE_COUNT = 6 + len(CHANNELS)
EPOCHS = 30
TOP_K = 10


def reverse(relation):
    source, name, target = relation
    return target, f"reverse_{name}", source


def model_input(case: Case, *, edge_features: bool = False) -> tuple[HeteroData, list[float]]:
    nodes, events = neighborhood(case)
    kind_by_id = {node: "account" for node in nodes}
    for event in events:
        kind_by_id[event.target] = RELATIONS[event.kind][2]
    by_kind = {kind: sorted(node for node in nodes if kind_by_id[node] == kind) for kind in NODE_TYPES}
    indices = {node: i for names in by_kind.values() for i, node in enumerate(names)}
    outgoing, incoming, devices, ips = Counter(), Counter(), Counter(), Counter()
    amounts: Counter[str] = Counter()
    edges: dict[tuple[str, str, str], list[tuple[int, int]]] = {
        edge: [] for relation in RELATIONS.values() for edge in (relation, reverse(relation))
    }
    attributes = {relation: [] for relation in edges}
    for event in events:
        transaction = event.kind == "transaction"
        completed = event.status == "COMPLETED"
        if transaction and not completed and not edge_features:
            continue
        relation = RELATIONS[event.kind]
        source, target = indices[event.source], indices[event.target]
        edges[relation].append((source, target))
        edges[reverse(relation)].append((target, source))
        if edge_features:
            age_minutes = (case.as_of - event.ts).total_seconds() / 60
            channel_flags = [float(transaction and event.channel == channel) for channel in CHANNELS]
            vector = [
                log1p(age_minutes) / log1p(24 * 60),
                float(age_minutes <= 15), float(age_minutes <= 60),
                log1p((event.amount or 0) / 100_000),
                float(transaction and completed),
                *channel_flags,
                float(transaction and not any(channel_flags)),
            ]
            attributes[relation].append(vector)
            attributes[reverse(relation)].append(vector)
        if transaction:
            if not completed:
                continue
            outgoing[event.source] += 1
            incoming[event.target] += 1
            amounts[event.source] += event.amount or 0
        elif event.kind == "device_event":
            devices[event.target] += 1
        else:
            ips[event.target] += 1

    data = HeteroData()
    for kind, names in by_kind.items():
        data[kind].x = torch.tensor([
            [float(node == case.root), log1p(outgoing[node]), log1p(incoming[node]),
             log1p(amounts[node] / 100_000), log1p(devices[node]), log1p(ips[node]),
             float(case.account_kind(node) == "merchant"), float(case.account_kind(node) == "payroll")]
            for node in names
        ], dtype=torch.float32).reshape(-1, FEATURE_COUNT)
    data["account"].is_root = torch.tensor([node == case.root for node in by_kind["account"]])
    for relation, pairs in edges.items():
        data[relation].edge_index = torch.tensor(pairs, dtype=torch.long).reshape(-1, 2).T.contiguous()
        if edge_features:
            data[relation].edge_attr = torch.tensor(
                attributes[relation], dtype=torch.float32,
            ).reshape(-1, EDGE_FEATURE_COUNT)
    # Fixed transforms use no statistics fitted on validation or test data.
    statistics = [
        outgoing[case.root], incoming[case.root], sum(outgoing.values()),
        len(by_kind["account"]), len(by_kind["device"]), len(by_kind["ip"]),
        max(incoming.values(), default=0), max(devices.values(), default=0),
        max(ips.values(), default=0), log1p(sum(amounts.values()) / 100_000),
    ]
    if edge_features:
        data.case_features = torch.tensor([[log1p(value) for value in statistics]], dtype=torch.float32)
    return data, statistics


class CaseGNN(nn.Module):
    def __init__(self, width: int = 24, feature_count: int = FEATURE_COUNT):
        super().__init__()
        relations = tuple(edge for relation in RELATIONS.values() for edge in (relation, reverse(relation)))
        self.project = nn.ModuleDict({kind: nn.Linear(feature_count, width) for kind in NODE_TYPES})
        self.layers = nn.ModuleList([
            HeteroConv({edge: SAGEConv((width, width), width) for edge in relations}, aggr="mean")
            for _ in range(2)
        ])
        self.rank = nn.Sequential(nn.Linear(width * 2, width), nn.ReLU(), nn.Dropout(0.15), nn.Linear(width, 1))

    def embeddings(self, graph):
        states = {kind: self.project[kind](features).relu() for kind, features in graph.x_dict.items()}
        for layer in self.layers:
            messages = layer(states, graph.edge_index_dict)
            states = {kind: (features + messages[kind]).relu() for kind, features in states.items()}
        return states["account"]

    def forward(self, graph):
        states = self.embeddings(graph)
        account = graph["account"]
        root_states = states[account.is_root]
        pooled = global_mean_pool(states, account.batch)
        return self.rank(torch.cat((root_states, pooled), dim=1)).flatten()


def encode(rows: list[Example], *, edge_features: bool = False):
    graphs, statistics = [], []
    for row in rows:
        graph, aggregates = model_input(row.case, edge_features=edge_features)
        graph.y = torch.tensor([row.label], dtype=torch.float32)
        graphs.append(graph)
        statistics.append(aggregates)
    return graphs, statistics


@torch.inference_mode()
def predict(model: nn.Module, graphs: list[HeteroData]) -> list[float]:
    model.eval()
    return [score for batch in DataLoader(graphs, batch_size=32) for score in model(batch).sigmoid().tolist()]


def ranking_metrics(rows: list[Example], scores) -> dict:
    if len(rows) != len(scores):
        raise ValueError("Every evaluation case must receive exactly one score")
    labels = [row.label for row in rows]
    order = sorted(range(len(rows)), key=lambda i: (-scores[i], -rows[i].case.as_of.timestamp(), rows[i].case.id))
    precision, recall, _ = precision_recall_curve(labels, scores)
    top = order[:TOP_K]
    return {
        "correct_at_10": sum(labels[i] for i in top),
        "precision_at_10": sum(labels[i] for i in top) / len(top),
        "pr_auc": float(auc(recall, precision)),
        "public_wifi_controls_in_top_10": sum(
            labels[i] == 0 and any(event.kind == "ip_event" for event in rows[i].case.events) for i in top
        ),
        "top_10": [rows[i].case.id for i in top],
    }


def split_rows(seed: int) -> dict[str, list[Example]]:
    rows = generate(seed)
    assert {name: len(items) for name, items in rows.items()} == EXPECTED_SIZES
    assert max(row.case.as_of for row in rows["train"]) < min(row.case.as_of for row in rows["validation"])
    assert max(row.case.as_of for row in rows["validation"]) < min(row.case.as_of for row in rows["test"])
    sets = [{row.family for row in records} for records in rows.values()]
    assert sum(map(len, sets)) == len(set.union(*sets))
    return rows


def fit_gnn(model: nn.Module, train, validation, validation_rows: list[Example], *, epochs: int = EPOCHS) -> int:
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.003, weight_decay=0.01)
    best_state, best_auc, best_epoch = None, -1.0, 0
    for epoch in range(1, epochs + 1):
        model.train()
        for batch in DataLoader(train, batch_size=32, shuffle=True):
            optimizer.zero_grad()
            binary_cross_entropy_with_logits(model(batch), batch.y).backward()
            optimizer.step()
        score = ranking_metrics(validation_rows, predict(model, validation))["pr_auc"]
        if score > best_auc:
            best_state = {key: tensor.detach().clone() for key, tensor in model.state_dict().items()}
            best_auc, best_epoch = score, epoch
    model.load_state_dict(best_state)
    return best_epoch


def evaluate(seed: int) -> tuple[dict, CaseGNN]:
    torch.manual_seed(seed)
    torch.set_num_threads(2)
    rows = split_rows(seed)
    train, train_stats = encode(rows["train"])
    validation, _ = encode(rows["validation"])
    test, test_stats = encode(rows["test"])
    model = CaseGNN()
    best_epoch = fit_gnn(model, train, validation, rows["validation"])

    logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    logistic.fit(train_stats, [row.label for row in rows["train"]])
    test_rows = rows["test"]
    metrics = {
        "rules": ranking_metrics(test_rows, [summary(row.case).score for row in test_rows]),
        "logistic": ranking_metrics(test_rows, logistic.predict_proba(test_stats)[:, 1]),
        "gnn": ranking_metrics(test_rows, predict(model, test)),
    }
    rules, stats, gnn = (metrics[name] for name in ("rules", "logistic", "gnn"))
    gates = {
        "one_more_correct_than_rules_at_10": gnn["correct_at_10"] >= rules["correct_at_10"] + 1,
        "pr_auc_at_least_rules": gnn["pr_auc"] >= rules["pr_auc"],
        "at_least_logistic_on_both_metrics": (
            gnn["correct_at_10"] >= stats["correct_at_10"] and gnn["pr_auc"] >= stats["pr_auc"]
        ),
    }
    return {
        "seed": seed,
        "versions": {"torch": torch.__version__, "torch_geometric": torch_geometric.__version__,
                     "scikit_learn": sklearn.__version__, "numpy": np.__version__},
        "splits": {name: {"cases": len(items), "positive": sum(item.label for item in items)}
                   for name, items in rows.items()},
        "selected_epoch": best_epoch,
        "test": metrics,
        "gates": gates,
        "passes_synthetic_benchmark": all(gates.values()),
    }, model


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=20261130)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--scores-out", type=Path, help="Export experimental scores from the active Neo4j snapshot.")
    args = parser.parse_args()
    report, model = evaluate(args.seed)
    if args.report:
        write_json(args.report, report)
    if args.scores_out:
        version, cases = load_neo4j_seed()
        alerts = [case for case in cases.values() if case.origin == "seed"]
        graphs = [model_input(case)[0] for case in alerts]
        write_json(args.scores_out, {
            "dataset_version": version,
            "model_version": f"hetero-sage-v1-seed{args.seed}",
            "scores": {case.id: round(value, 6) for case, value in zip(alerts, predict(model, graphs), strict=True)},
        })
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
