"""Regenerate the checked-in API contracts and an integration fixture."""

import json
import tempfile
from pathlib import Path

from pydantic.json_schema import models_json_schema

from apps.api.app import contracts
from apps.api.app.graph.analysis import execute
from apps.api.app.graph.store import load_seed
from apps.api.app.main import app
from scripts.seed_demo import ROOT, build


def write(name: str, value: dict):
    path = ROOT / "packages/contracts" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    write("openapi.json", app.openapi())
    models = [
        cls
        for cls in vars(contracts).values()
        if isinstance(cls, type)
        and issubclass(cls, contracts.Model)
        and cls != contracts.Model
    ]
    _, schema = models_json_schema(
        [(cls, "validation") for cls in models], title="Fraud Investigation Copilot"
    )
    write(
        "demo.schema.json",
        {"$schema": "https://json-schema.org/draft/2020-12/schema", **schema},
    )
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "demo.sqlite"
        build(db)
        _, cases = load_seed(db)
        view = execute(
            cases["A01"],
            contracts.Plan(intent="case_summary", root_account_id="V001"),
            "fixture-r0",
        )
        write("fixtures/a01.json", view.model_dump(mode="json"))
