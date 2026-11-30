"""Export only the eligible warning scores from an offline LedgerSAGE report."""

import argparse
import json
from pathlib import Path

from apps.api.app.graph.business_scope import linked_payouts
from apps.api.app.graph.neo4j_store import load_neo4j_seed
from apps.api.app.graph.ranking import SnapshotRanking


def export(report: Path, out: Path) -> None:
    version, cases = load_neo4j_seed()
    data = json.loads(report.read_text(encoding="utf-8"))
    eligible = {cid for cid, case in cases.items() if case.origin == "seed" and linked_payouts(case)}
    artifact = SnapshotRanking(
        dataset_version=data["dataset_version"], scope="payroll_refund", model_version=data["model_version"],
        scores={cid: row["shadow_score"] for cid, row in data["cases"].items() if row["kind"] == "seed"},
    )
    if (data["mode"] != "offline-shadow" or artifact.dataset_version != version
            or not eligible or artifact.scores.keys() != eligible):
        raise ValueError("Shadow report does not match the eligible alerts in the active Neo4j snapshot")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(artifact.model_dump_json(indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shadow-report", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    export(args.shadow_report, args.out)
