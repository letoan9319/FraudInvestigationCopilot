import json

import httpx
import pytest
from apps.api.app.ai.providers.deepseek import DeepSeekProvider
from apps.api.app.ai.providers.gemini import GeminiProvider
from scripts.eval_planner import evaluate, main
from scripts.seed_demo import DATA, build


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    path = tmp_path_factory.mktemp("planner-eval") / "demo.sqlite"
    build(path)
    return path


@pytest.fixture
def prompts(tmp_path):
    corpus = json.loads((DATA / "eval_prompts_vi.json").read_text(encoding="utf-8"))
    # One non-template trace, one ambiguous request, and one locally rejected account.
    subset = [item for item in corpus if item["id"] in {"P03", "P18", "P19"}]
    path = tmp_path / "prompts.json"
    path.write_text(json.dumps(subset), encoding="utf-8")
    return path


def test_template_corpus_matches_graph_evidence(dataset):
    report = evaluate("template", dataset, DATA / "eval_prompts_vi.json")
    assert report["passed"] == report["total"] == 20
    assert report["field_breakdown"]["evidence_ids"] == {"passed": 17, "total": 17, "accuracy": 1.0}
    assert report["verified_live_plans"] == 0
    assert all(row["provider_attempts"] == [] for row in report["results"])


@pytest.mark.parametrize("provider", ["auto", "gemini", "deepseek"])
def test_live_preflight_requires_selected_provider_key(monkeypatch, capsys, provider):
    for name in ("gemini", "deepseek"):
        value = " " if provider in ("auto", name) else "unused-test-key"
        monkeypatch.setenv(f"{name.upper()}_API_KEY", value)
    with pytest.raises(SystemExit) as exc:
        main(["--mode", "live", "--provider", provider])
    assert exc.value.code == 2
    assert "Live evaluation requires" in capsys.readouterr().err


@pytest.fixture
def unavailable_gemini(monkeypatch):
    transport = httpx.MockTransport(lambda request: httpx.Response(503))
    adapter = GeminiProvider("fixture-key", transport=transport)
    monkeypatch.setattr(GeminiProvider, "from_env", lambda: adapter)


def test_fallback_can_meet_accuracy_threshold_but_still_fail_live(
    dataset, prompts, unavailable_gemini, monkeypatch, capsys
):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    result = main(
        ["--mode", "live", "--dataset", str(dataset), "--prompts", str(prompts), "--min-pass", "2", "--json"]
    )
    output = capsys.readouterr()
    report = json.loads(output.out)
    assert result == 1
    assert report["passed"] == 2
    assert report["verified_live_plans"] == 0
    trace, ambiguous, outside_scope = report["results"]
    assert trace["source"] == "template" and trace["provider_attempts"] == ["gemini"]
    assert ambiguous["actual"]["action"] == "unavailable" and not ambiguous["passed"]
    assert outside_scope["source"] == "local" and outside_scope["provider_attempts"] == []


@pytest.mark.parametrize("provider", ["auto", "deepseek"])
def test_live_records_fallback_and_checks_returned_evidence(
    dataset, prompts, unavailable_gemini, monkeypatch, capsys, provider
):
    def respond(request):
        prompt = json.loads(request.content)["messages"][-1]["content"]
        decision = {"action": "clarify"}
        if "1 hop" in prompt:
            decision = {
                "action": "plan",
                "intent": "trace_flow",
                "root_account_id": "V001",
                "window_hours": 1,
                "max_hops": 1,
            }
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(decision)}}]})

    deepseek = DeepSeekProvider("fixture-key", transport=httpx.MockTransport(respond))
    monkeypatch.setattr(DeepSeekProvider, "from_env", lambda: deepseek)
    args = [
        "--mode",
        "live",
        "--provider",
        provider,
        "--dataset",
        str(dataset),
        "--prompts",
        str(prompts),
        "--min-pass",
        "2",
        "--json",
    ]
    assert main(args) == 0
    report = json.loads(capsys.readouterr().out)
    trace, ambiguous, _ = report["results"]
    assert report["passed"] == 3 and report["verified_live_plans"] == 1
    assert report["by_source"]["deepseek"]["total"] == 2
    assert report["by_source"]["deepseek"]["passed"] == 2
    assert trace["provider_attempts"] == (["gemini", "deepseek"] if provider == "auto" else ["deepseek"])
    assert trace["actual"]["evidence_ids"] == ["T101"]
    assert ambiguous["source"] == "deepseek" and ambiguous["actual"]["action"] == "clarify"

    rows = json.loads(prompts.read_text(encoding="utf-8"))
    rows[0]["expected"]["evidence_ids"] = ["T104"]
    prompts.write_text(json.dumps(rows), encoding="utf-8")
    assert main(args) == 1
    failed = json.loads(capsys.readouterr().out)
    assert failed["passed"] == 2 and failed["verified_live_plans"] == 0
    assert failed["field_breakdown"]["evidence_ids"]["passed"] == 0
    assert failed["by_source"]["deepseek"]["passed"] == 1
