from pathlib import Path

import pytest
from pydantic_ai import models as ai_models
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from streamlit.testing.v1 import AppTest

import storage
from evals.finder.dataset import cases, catalog
from evals.finder import run
from recipe_finder import agent as finder


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)
    monkeypatch.setattr(finder, "configure_observability", lambda: None)


def test_fixed_cases_pass_without_models_or_live_library(monkeypatch):
    monkeypatch.setattr(storage, "list_recipes", lambda: pytest.fail("Must not read live recipes"))
    monkeypatch.setattr(finder, "suggest_recipes", lambda *a, **k: pytest.fail("Free eval must not call agent"))
    first, second = run.run_suite(), run.run_suite()
    assert run.summarize(first) == {"cases": 10, "passed": 10, "failed": 0, "errors": 0, "mean_recall_at_5": 1.0}
    assert first["dataset_sha256"] == second["dataset_sha256"]
    assert first["id"] != second["id"]
    assert first["model"] is None
    assert first["dataset_snapshot"]["recipes"]
    assert all(entry["input_tokens"] is None for entry in first["results"])


def test_scores_detect_missed_recipes_false_matches_and_wrong_classification():
    case = next(case for case in cases() if case.id == "missing-ingredient")
    missing = run.score(case, [])
    assert missing["recall_at_5"] == 0 and not missing["passed"]
    wrong = run.score(case, [{"key": "salad", "available": ["chickpeas", "onions"], "missing": []}, {"key": "eggs"}], pantry=["chickpeas", "onions"])
    assert wrong["precision_at_5"] == 0.5
    assert wrong["recall_at_5"] == 1
    assert not wrong["checks"]["salad.missing"]
    assert not wrong["checks"]["pantry_interpretation"]
    no_overlap = next(case for case in cases() if case.id == "no-overlap")
    assert run.score(no_overlap, [])["passed"]
    assert run.score(no_overlap, [])["recall_at_5"] is None
    assert not run.score(no_overlap, [{"key": "pasta"}])["passed"]


def test_agent_mode_exercises_actual_tool_and_records_usage():
    def model(messages, info):
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("search_recipes", {"ingredients": ["chickpeas"]})])
        return ModelResponse(parts=[TextPart("Done")])
    report = run.run_suite("agent", ["missing-ingredient"], agent=finder.create_finder_agent(FunctionModel(model)))
    entry = report["results"][0]
    assert entry["scores"]["passed"]
    assert entry["tool_calls"] == [{"name": "search_recipes", "ingredients": ["chickpeas"]}]
    assert entry["input_tokens"] is not None
    assert report["agent_instructions"] == finder.INSTRUCTIONS
    assert entry["pantry"] == ["chickpeas"]


def test_failed_agent_calls_remain_errors_without_raw_messages(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("Provider payload with secret MUST NOT be persisted")
    monkeypatch.setattr(finder, "suggest_recipes", fail)
    report = run.run_suite("agent", ["no-overlap"])
    assert run.summarize(report)["errors"] == 1
    assert report["results"][0]["scores"] is None
    assert report["results"][0]["error_type"] == "RuntimeError"
    assert "MUST NOT" not in str(report)


def test_report_history_preserves_original_outputs_and_avoids_library_writes():
    assert run.list_reports() == []
    assert not storage.DATA.exists() or not list(storage.DATA.iterdir())
    report = run.run_suite()
    path = run.save_report(report)
    original = path.read_bytes()
    run.save_report(run.run_suite())
    assert len(run.list_reports()) == 2
    assert path.read_bytes() == original
    with pytest.raises(FileExistsError):
        run.save_report(report)
    assert not (storage.DATA / "recipes.sqlite3").exists()


def test_invalid_case_selection_rejected():
    with pytest.raises(ValueError):
        run.run_suite("agent", ["invalid"])
    with pytest.raises(ValueError):
        run.run_suite("invalid")


def test_eval_ui_only_runs_explicit_buttons_and_keeps_history(monkeypatch):
    calls = []
    original = run.run_suite
    def capture(*args, **kwargs):
        calls.append(args)
        assert not args  # only free mode in this test
        return original(*args, **kwargs)
    monkeypatch.setattr("evals.finder.app.run_suite", capture)
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run()
    app.sidebar.radio[0].set_value("Evaluations").run()
    next(r for r in app.radio if r.label == "Evaluation type").set_value("Recipe finder").run()
    assert not app.exception and not calls
    next(button for button in app.button if button.label == "Run free matching evals").click().run()
    assert not app.exception
    assert next(metric for metric in app.metric if metric.label == "Passed").value == "10"
    app.run()
    assert len(calls) == 1
    assert len(run.list_reports()) == 1
