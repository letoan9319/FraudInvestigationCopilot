"""Optional, snapshot-bound experimental ranking scores."""

from pathlib import Path

from ..contracts import GNNRanking


class SnapshotRanking(GNNRanking):
    dataset_version: str


def load_ranking(
    path: Path, version: str, alert_ids: set[str], *, business_alert_ids: set[str] | None = None,
) -> GNNRanking:
    artifact = SnapshotRanking.model_validate_json(path.read_bytes())
    eligible = business_alert_ids if artifact.scope == "payroll_refund" else alert_ids
    if artifact.dataset_version != version or not eligible or artifact.scores.keys() != eligible:
        raise ValueError("GNN scores do not cover the current snapshot")
    return GNNRanking(model_version=artifact.model_version, scores=artifact.scores, scope=artifact.scope)
