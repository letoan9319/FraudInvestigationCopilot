"""Optional, snapshot-bound experimental ranking scores."""

from pathlib import Path

from ..contracts import GNNRanking


class SnapshotRanking(GNNRanking):
    dataset_version: str


def load_ranking(path: Path, version: str, alert_ids: set[str]) -> GNNRanking:
    artifact = SnapshotRanking.model_validate_json(path.read_bytes())
    if artifact.dataset_version != version or artifact.scores.keys() != alert_ids:
        raise ValueError("GNN scores do not cover the current snapshot")
    return GNNRanking(model_version=artifact.model_version, scores=artifact.scores)
