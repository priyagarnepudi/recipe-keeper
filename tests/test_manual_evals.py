import io
from pathlib import Path

import pytest
from PIL import Image
from pydantic_ai import models as ai_models
from streamlit.testing.v1 import AppTest

import storage as library
from models import RecipeContent
from evals.manual import run as runner
from evals.manual import storage as evaluations


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "DATA", tmp_path)
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)


def png(color):
    buffer = io.BytesIO()
    Image.new("RGB", (3, 3), color).save(buffer, format="PNG")
    return buffer.getvalue()


def make_run(title="Curry"):
    return evaluations.save_run(
        recipe_id="source-recipe", recipe_title=title,
        images=[png("red"), png("blue")],
        output=RecipeContent(title=title, ingredients=["1 cup peas"], instructions=["Heat peas."]),
        model="test-model", instructions="Test instructions", elapsed_seconds=0.5,
    )


def test_snapshot_survives_library_changes_and_labels():
    raw = png("red")
    recipe = library.save_recipe("Curry", [raw])
    run_id = make_run()
    original = evaluations.list_runs()[0]
    library.update_recipe_content(recipe.id, RecipeContent(title="Changed", ingredients=["2 cups peas"]))
    library.image_path(recipe.images[0]).write_bytes(png("green"))
    evaluations.save_label(run_id, "bad", "Incorrect quantity")
    changed = evaluations.list_runs()[0]
    for field in ["output", "instructions", "model", "created_at", "rubric_version"]:
        assert changed[field] == original[field]
    assert evaluations.get_images(run_id) == [png("red"), png("blue")]
    assert changed["label"] == "bad"
    assert changed["comment"] == "Incorrect quantity"
    assert library.list_recipes()[0].content.ingredients == ["2 cups peas"]


def test_bad_requires_comment_and_unlabel_is_supported():
    run_id = make_run()
    with pytest.raises(ValueError):
        evaluations.save_label(run_id, "bad", "  ")
    assert evaluations.list_runs()[0]["label"] is None
    evaluations.save_label(run_id, "good", "Checked")
    evaluations.save_label(run_id, None, "Cannot read source")
    assert evaluations.list_runs()[0]["label"] is None
    with pytest.raises(ValueError):
        evaluations.save_label(run_id, "invalid", "Comment")
    with pytest.raises(ValueError):
        evaluations.save_label("nonexistent", "good", "")


def test_runner_uses_only_ordered_sources_not_corrected_content(monkeypatch):
    images = [png("blue"), png("red")]
    recipe = library.save_recipe("Curry", images, RecipeContent(title="Curry", ingredients=["SECRET REFERENCE"]))
    before = library.list_recipes()
    def fake_extract(raw, title):
        assert raw == images
        assert title == "Curry"
        return RecipeContent(title="Raw model title", ingredients=["1 cup peas"])
    monkeypatch.setattr(runner.extraction, "extract_recipe", fake_extract)
    monkeypatch.setenv("RECIPE_MODEL", "test-model")
    first = runner.create_evaluation(recipe.id)
    second = runner.create_evaluation(recipe.id)
    assert first != second
    assert len(evaluations.list_runs()) == 2
    assert evaluations.get_images(first) == images
    assert library.list_recipes() == before
    assert evaluations.list_runs()[0]["output"]["ingredients"] == ["1 cup peas"]


def test_failed_extraction_saves_no_partial_run(monkeypatch):
    recipe = library.save_recipe("Curry", [png("red")])
    def fail(*args):
        raise RuntimeError("test API failure")
    monkeypatch.setattr(runner.extraction, "extract_recipe", fail)
    with pytest.raises(RuntimeError):
        runner.create_evaluation(recipe.id)
    assert evaluations.list_runs() == []


def open_eval_app():
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run()
    app.sidebar.radio[0].set_value("Evaluations").run()
    assert not app.exception
    return app


def button(app, label):
    return next(item for item in app.button if item.label == label)


def test_ui_bad_comment_validation_and_fresh_session_persistence():
    run_id = make_run()
    app = open_eval_app()
    next(item for item in app.radio if item.label == "Your judgment").set_value("Bad")
    button(app, "Save label").click().run()
    assert any("Add a comment" in item.value for item in app.error)
    assert evaluations.list_runs()[0]["label"] is None
    app.text_area[0].set_value("Missing ingredient")
    button(app, "Save label").click().run()
    assert not app.exception
    assert evaluations.list_runs()[0]["label"] == "bad"
    fresh = open_eval_app()
    assert next(item for item in fresh.radio if item.label == "Your judgment").value == "Bad"
    assert fresh.text_area[0].value == "Missing ingredient"
    assert evaluations.list_runs()[0]["id"] == run_id


def test_ui_create_run_and_next_does_not_rerun_extraction(monkeypatch):
    library.save_recipe("Curry", [png("red")])
    previous_id = make_run("Earlier curry")
    calls = []
    def fake_extract(raw, title):
        calls.append(title)
        return RecipeContent(title=title, ingredients=["1 cup peas"])
    monkeypatch.setattr(runner.extraction, "extract_recipe", fake_extract)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-no-network")
    app = open_eval_app()
    button(app, "Run extraction for evaluation").click().run()
    assert not app.exception
    assert not app.error
    assert len(calls) == 1
    next(item for item in app.radio if item.label == "Your judgment").set_value("Good")
    button(app, "Save label & next").click().run()
    assert not app.exception
    assert not app.error
    assert app.session_state["eval_selected"] == previous_id
    assert len(calls) == 1
    assert sum(item["label"] == "good" for item in evaluations.list_runs()) == 1
