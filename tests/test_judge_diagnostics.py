import io
import json
import sqlite3
from contextlib import nullcontext

import pytest
from PIL import Image
from pydantic import ValidationError
from pydantic_ai import models as ai_models
from pydantic_ai.models.test import TestModel
from pydantic_ai.exceptions import UnexpectedModelBehavior

import extraction
import storage as library
from evals.manual import judge
from evals.manual import storage as evaluations
from evals.manual.diagnostics import describe_error, safe_details
from evals.manual.judge_storage import list_attempts


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "DATA", tmp_path)
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)
    monkeypatch.setattr(extraction, "configure_observability", lambda: None)
    monkeypatch.setattr(extraction.logfire, "span", lambda *a, **k: nullcontext())


def test_schema_chain_is_useful_without_raw_input_or_secrets():
    secret = "sk-PRIVATE-API-KEY"
    try:
        try:
            judge.JudgeVerdict.model_validate({"label": "bad", "reasoning": secret, "issues": []})
        except ValidationError as error:
            raise UnexpectedModelBehavior("Exceeded maximum output retries (1)") from error
    except UnexpectedModelBehavior as error:
        diagnostic = describe_error(error)
    assert "retries" in diagnostic["summary"]
    assert diagnostic["validation_details"][0]["rule"] == "Bad needs evidenced issues; Good must have no issues."
    assert secret not in json.dumps(diagnostic)


def test_field_details_are_allowlisted():
    details = safe_details([{"loc": ["issues", 0, "extraction_quote"], "type": "missing", "msg": "secret", "input": "secret"}, {"loc": ["sk-PRIVATE"], "type": "sk-PRIVATE", "ctx": {"error": "secret"}}])
    assert details[0] == {"field": "issues.0.extraction_quote", "rule": "Required field is missing."}
    assert "secret" not in json.dumps(details)
    assert "sk-PRIVATE" not in json.dumps(details)
    diagnostic = describe_error(RuntimeError("Authorization: Bearer PRIVATE"))
    assert "PRIVATE" not in json.dumps(diagnostic)


def test_real_pydantic_ai_validation_failure_is_captured():
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), "green").save(buffer, format="PNG")
    run_id = evaluations.save_run(recipe_id="test", recipe_title="Curry", images=[buffer.getvalue()], output=judge_output(), model="test", instructions="test", elapsed_seconds=0)
    # Valid JSON, but the v2 cross-field rule is violated on every model attempt.
    agent = judge.create_judge(TestModel(custom_output_args={"label": "bad", "reasoning": "PRIVATE RESPONSE", "issues": []}))
    judge.judge_run(run_id, agent=agent)
    result = list_attempts()[0]
    assert result["error"] == "UnexpectedModelBehavior"
    assert result["verdict"] is None
    assert result["diagnostics"]["validation_details"]
    assert any("Bad needs evidenced issues" in item["rule"] for item in result["diagnostics"]["validation_details"])
    assert "PRIVATE RESPONSE" not in json.dumps(result["diagnostics"])


def judge_output():
    from models import RecipeContent
    return RecipeContent(title="Curry")


def test_existing_database_migrates_without_losing_history():
    with evaluations.connect() as db:
        db.execute("""CREATE TABLE judge_attempts (id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
        created_at TEXT NOT NULL, model TEXT NOT NULL, version TEXT NOT NULL,
        instructions TEXT NOT NULL, elapsed REAL NOT NULL, verdict TEXT, error TEXT,
        input_tokens INTEGER, output_tokens INTEGER)""")
        db.execute("INSERT INTO judge_attempts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", ("old", "source", "2026-01-01", "mini", "v1", "prompt", 1, None, "UnexpectedModelBehavior", None, None))
    rows = list_attempts()
    assert rows[0]["id"] == "old"
    assert rows[0]["diagnostics"] is None


def test_evidence_diagnostics_identify_issue_field_and_screenshot():
    from evals.manual.diagnostics import EvidenceValidationError
    quote_error = EvidenceValidationError("quotation", issue_number=2, field="instructions")
    diagnostic = describe_error(quote_error)
    assert diagnostic["validation_details"] == [{"field": "issues.2.instructions", "rule": "Issue 2: quotation not found in instructions."}]
    image_error = EvidenceValidationError("screenshot", issue_number=1, field="source_evidence", cited_screenshot=2, screenshot_count=1)
    detail = describe_error(image_error)["validation_details"][0]
    assert detail["rule"] == "Issue 1: cited screenshot 2, but this run has 1 screenshot(s)."


def test_evidence_failure_persists_safe_details_and_known_usage():
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), "green").save(buffer, format="PNG")
    run_id = evaluations.save_run(recipe_id="test", recipe_title="Curry", images=[buffer.getvalue()], output=judge_output(), model="test", instructions="test", elapsed_seconds=0)
    issue = {
        "category": "extraction_error",
        "source_evidence": [{"screenshot_number": 1, "quote": "PRIVATE SOURCE TEXT"}],
        "extraction_field": "instructions", "extraction_quote": "PRIVATE FABRICATED QUOTE",
        "absence_description": None, "explanation": "PRIVATE EXPLANATION",
    }
    agent = judge.create_judge(TestModel(custom_output_args={"label": "bad", "reasoning": "PRIVATE RESPONSE", "issues": [issue]}))
    judge.judge_run(run_id, agent=agent)
    result = list_attempts()[0]
    assert result["error"] == "EvidenceValidationError"
    assert result["verdict"] is None
    assert result["input_tokens"] is not None
    assert result["output_tokens"] is not None
    assert result["diagnostics"]["validation_details"][0]["field"] == "issues.1.instructions"
    assert "PRIVATE" not in json.dumps(result["diagnostics"])
