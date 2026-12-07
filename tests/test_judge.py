import io
from contextlib import nullcontext
from pathlib import Path

import pytest
from PIL import Image
from pydantic_ai import models as ai_models
from pydantic_ai.models.test import TestModel
from streamlit.testing.v1 import AppTest

import extraction
import storage as library
from models import RecipeContent
from evals.manual import judge
from evals.manual import storage as evaluations
from evals.manual.judge_storage import latest_attempts, list_attempts
from evals.manual.metrics import compare


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "DATA", tmp_path)
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)
    monkeypatch.setattr(extraction, "configure_observability", lambda: None)
    monkeypatch.setattr(extraction.logfire, "span", lambda *a, **k: nullcontext())


def make_run():
    buffer = io.BytesIO()
    Image.new("RGB", (3, 3), "green").save(buffer, format="PNG")
    return evaluations.save_run(
        recipe_id="source", recipe_title="Curry", images=[buffer.getvalue()],
        output=RecipeContent(title="Curry", ingredients=["1 cup peas"]),
        model="extract-model", instructions="Extract recipe", elapsed_seconds=0.1,
    )



def missing_warning_issue():
    return {
        "category": "source_ambiguity_unflagged",
        "source_evidence": [{"screenshot_number": 1, "quote": "Ingredients only"}],
        "extraction_field": "warnings", "extraction_quote": None,
        "absence_description": "No warning about absent instructions",
        "explanation": "Instructions are visibly absent but warnings are empty.",
    }


def test_judge_receives_only_output_and_images_and_preserves_human_data():
    run_id = make_run()
    evaluations.save_label(run_id, "bad", "HUMAN_COMMENT_SECRET")
    before = evaluations.list_runs()
    real_agent = judge.create_judge(TestModel(custom_output_args={"label": "bad", "reasoning": "Cooking instructions are absent without a warning.", "issues": [missing_warning_issue()]}))
    class Capture:
        def run_sync(self, prompt, **kwargs):
            self.prompt = prompt
            assert kwargs["usage_limits"].request_limit == 3
            return real_agent.run_sync(prompt, **kwargs)
    capture = Capture()
    judge.judge_run(run_id, agent=capture)
    assert "HUMAN_COMMENT_SECRET" not in capture.prompt[0]
    assert '"label"' not in capture.prompt[0]
    assert capture.prompt[1].data == evaluations.get_images(run_id)[0]
    assert evaluations.list_runs() == before
    attempt = list_attempts()[0]
    assert attempt["verdict"]["label"] == "bad"
    assert attempt["input_tokens"] is not None
    assert attempt["error"] is None


def test_failed_attempt_does_not_become_bad_and_history_is_retained():
    run_id = make_run()
    evaluations.save_label(run_id, "good", "")
    agent = judge.create_judge(TestModel(custom_output_args={"label": "good", "reasoning": "Matches.", "issues": []}))
    judge.judge_run(run_id, agent=agent)
    class Broken:
        def run_sync(self, *args, **kwargs):
            raise RuntimeError("PRIVATE API ERROR DETAILS")
    judge.judge_run(run_id, agent=Broken())
    assert len(list_attempts()) == 2
    latest = latest_attempts(judge.model_name(), judge.JUDGE_VERSION)
    assert latest[run_id]["verdict"] is None
    assert latest[run_id]["error"] == "RuntimeError"
    assert "PRIVATE" not in str(list_attempts())
    report = compare(evaluations.list_runs(), latest)
    assert report["errors"] == 1
    assert report["compared"] == 0
    assert report["accuracy"] is None


def test_confusion_matrix_and_zero_denominators():
    runs = [{"id": str(i), "recipe_title": "Recipe", "label": label} for i, label in enumerate(["bad", "bad", "good", "good", None, "good", "bad"])]
    attempts = {str(i): {"error": None, "verdict": {"label": label, "reasoning": "Evidence"}} for i, label in enumerate(["bad", "good", "bad", "good", "bad"])}
    attempts["6"] = {"error": "Timeout", "verdict": None}
    report = compare(runs, attempts)
    assert (report["tp"], report["tn"], report["fp"], report["fn"]) == (1, 1, 1, 1)
    assert report["accuracy"] == report["bad_precision"] == report["bad_recall"] == 0.5
    assert report["pending"] == report["errors"] == report["unlabelled"] == 1
    assert len(report["disagreements"]) == 2
    assert compare([], {})["accuracy"] is None
    only_good = compare(runs[3:4], {"3": attempts["3"]})
    assert only_good["accuracy"] == 1
    assert only_good["bad_precision"] is None
    assert only_good["bad_recall"] is None


def test_ui_judges_only_unjudged_labels_and_never_on_refresh(monkeypatch):
    run_id = make_run()
    evaluations.save_label(run_id, "bad", "No missing-information warning")
    calls = []
    original = judge.judge_run
    def fake_judge(key):
        calls.append(key)
        agent = judge.create_judge(TestModel(custom_output_args={"label": "bad", "reasoning": "Missing warning", "issues": [missing_warning_issue()]}))
        return original(key, agent=agent)
    monkeypatch.setattr(judge, "judge_run", fake_judge)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py", default_timeout=15).run()
    app.sidebar.radio[0].set_value("Evaluations").run()
    assert calls == []
    next(b for b in app.button if b.label == "Judge unjudged labelled runs").click().run()
    assert not app.exception
    assert not app.error
    assert calls == [run_id]
    assert next(metric for metric in app.metric if metric.label == "Agreement accuracy").value == "100.0%"
    app.run()
    assert calls == [run_id]
    assert next(b for b in app.button if b.label == "Judge unjudged labelled runs").disabled


def test_v2_rejects_bad_without_evidence_and_inconsistent_good():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        judge.JudgeVerdict(label="bad", reasoning="Unsupported", issues=[])
    with pytest.raises(ValidationError):
        judge.JudgeVerdict(label="good", reasoning="Contradictory", issues=[missing_warning_issue()])


def test_v2_checks_extraction_quotes_and_screenshot_bounds():
    issue = missing_warning_issue()
    issue.update(extraction_field="instructions", extraction_quote="Add flax egg, beating well.", absence_description=None)
    verdict = judge.JudgeVerdict(label="bad", reasoning="Source conflict not warned about", issues=[issue])
    output = {"instructions": ["Add flax egg, beating well."]}
    judge.validate_evidence(verdict, output, 1)
    with pytest.raises(ValueError, match="quotation"):
        judge.validate_evidence(verdict, {"instructions": ["Add egg."]}, 1)
    verdict.issues[0].source_evidence[0].screenshot_number = 2
    with pytest.raises(ValueError, match="screenshot"):
        judge.validate_evidence(verdict, output, 1)


def test_v1_is_retained_but_excluded_from_v2_comparison():
    from evals.manual.judge_storage import save_attempt
    run_id = make_run()
    save_attempt(run_id=run_id, model=judge.model_name(), version="recipe-judge-v1", instructions="Old prompt", elapsed=1, verdict={"label": "bad", "reasoning": "Old explanation", "issues": ["Old free text"]})
    assert latest_attempts(judge.model_name(), judge.JUDGE_VERSION) == {}
    assert latest_attempts(judge.model_name(), "recipe-judge-v1")[run_id]["verdict"]["issues"] == ["Old free text"]
    assert len(list_attempts()) == 1


def test_invalid_evidence_is_saved_as_error_not_bad_verdict():
    run_id = make_run()
    issue = missing_warning_issue()
    issue.update(extraction_field="instructions", extraction_quote="Invented quoted step", absence_description=None)
    agent = judge.create_judge(TestModel(custom_output_args={"label": "bad", "reasoning": "Unverified claim", "issues": [issue]}))
    judge.judge_run(run_id, agent=agent)
    attempt = list_attempts()[0]
    assert attempt["error"] == "EvidenceValidationError"
    assert attempt["verdict"] is None
