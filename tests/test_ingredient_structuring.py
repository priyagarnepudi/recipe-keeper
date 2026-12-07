import io
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError
from pydantic_ai import models as ai_models
from pydantic_ai.models.test import TestModel
from streamlit.testing.v1 import AppTest

import extraction
import ingredient_structuring as structuring
import storage
from ingredient_review import parse_review
from models import StructuredIngredient, RecipeContent, parse_amount


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)
    monkeypatch.setattr(extraction, "configure_observability", lambda: None)


def row(original="½ cup chickpeas, drained", **changes):
    fields = dict(original_text=original, name="chickpeas", quantity="1/2", unit="cup", preparation="drained", needs_review=False)
    fields.update(changes)
    return StructuredIngredient(**fields)


def recipe():
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), "green").save(buffer, format="PNG")
    content = RecipeContent(title="Curry", ingredients=["½ cup chickpeas, drained"], instructions=["Heat chickpeas."])
    return storage.save_recipe("Curry", [buffer.getvalue()], content)


@pytest.mark.parametrize("value, expected", [("½", "1/2"), ("1½", "3/2"), ("1 1/2", "3/2"), ("0.5", "1/2"), ("1/3", "1/3"), ("2", "2"), (None, None), ("", None)])
def test_exact_amounts(value, expected):
    assert parse_amount(value) == expected


@pytest.mark.parametrize("value", ["to taste", "2–3", "0", "-2", "1/0", "nan", "inf", True])
def test_invalid_amounts_are_not_guessed(value):
    with pytest.raises(ValueError):
        parse_amount(value)


def test_ranges_unknowns_and_original_wording():
    ranged = row("2–3 fresh tomatoes", name="fresh tomatoes", quantity="2", quantity_max="3", unit=None)
    assert ranged.quantity == "2"
    assert ranged.quantity_max == "3"
    assert ranged.original_text == "2–3 fresh tomatoes"
    unknown = row("Salt to taste", name="salt", quantity=None, unit=None, needs_review=False)
    assert unknown.quantity is None
    assert unknown.needs_review
    with pytest.raises(ValidationError):
        row(quantity="3", quantity_max="2")
    with pytest.raises(ValidationError):
        row(quantity=None, quantity_max="2")
    assert row("1 cup canned tomatoes", name="canned tomatoes").name != ranged.name


def test_structurer_preserves_source_lines_and_is_explicit():
    expected = row()
    agent = structuring.create_structuring_agent(TestModel(custom_output_args={"ingredients": [expected.model_dump()]}))
    class Capture:
        def run_sync(self, prompt, **kwargs):
            self.prompt = prompt
            assert kwargs["usage_limits"].request_limit == 3
            return agent.run_sync(prompt, **kwargs)
    capture = Capture()
    result = structuring.structure_ingredients([expected.original_text], agent=capture)
    assert result == [expected]
    assert "chickpeas" in capture.prompt
    bad = structuring.create_structuring_agent(TestModel(custom_output_args={"ingredients": [row("Changed line").model_dump()]}))
    with pytest.raises(ValueError, match="changed or omitted"):
        structuring.structure_ingredients([expected.original_text], agent=bad)


def test_legacy_content_loads_and_edited_rows_validate():
    saved = recipe()
    assert saved.content.structured_ingredients == []
    edited = row().model_dump()
    edited["quantity"] = "3/4"
    parsed = parse_review([edited], saved.content.ingredients)
    assert parsed[0].quantity == "3/4"
    updated = RecipeContent(**dict(saved.content.model_dump(), structured_ingredients=parsed))
    storage.update_recipe_content(saved.id, updated)
    loaded = storage.list_recipes()[0]
    assert loaded.id == saved.id
    assert loaded.images == saved.images
    assert loaded.content.ingredients == saved.content.ingredients
    assert loaded.content.structured_ingredients[0].quantity == "3/4"
    with pytest.raises(ValueError):
        parse_review([edited], ["Another line"])
    with pytest.raises(ValidationError):
        RecipeContent(title="Bad", ingredients=["Another line"], structured_ingredients=parsed)


def open_app():
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py", default_timeout=15).run()
    assert not app.exception
    return app


def test_saved_recipe_structuring_does_not_write_until_review_saved(monkeypatch):
    saved = recipe()
    calls = []
    def fake_structure(lines):
        calls.append(lines)
        return [row()]
    monkeypatch.setattr("ingredient_review.structure_ingredients", fake_structure)
    monkeypatch.setenv("OPENAI_API_KEY", "offline-test")
    app = open_app()
    next(button for button in app.button if button.label == "Structure ingredients").click().run()
    assert not app.exception
    assert storage.list_recipes()[0].content.structured_ingredients == []
    assert len(calls) == 1
    next(button for button in app.button if button.label == "Save structured ingredients").click().run()
    assert not app.exception
    assert not app.error
    loaded = storage.list_recipes()[0]
    assert loaded.id == saved.id
    assert loaded.content.structured_ingredients == [row()]
    assert loaded.images == saved.images
    fresh = open_app()
    assert any("Structured ingredients saved" in element.value for element in fresh.caption)
    assert len(calls) == 1


def test_discard_structured_draft_leaves_recipe_unchanged(monkeypatch):
    saved = recipe()
    monkeypatch.setattr("ingredient_review.structure_ingredients", lambda lines: [row()])
    monkeypatch.setenv("OPENAI_API_KEY", "offline-test")
    app = open_app()
    next(button for button in app.button if button.label == "Structure ingredients").click().run()
    next(button for button in app.button if button.label == "Discard ingredient draft").click().run()
    assert not app.exception
    assert storage.list_recipes() == [saved]


def test_new_extraction_review_preserves_structure_until_original_lines_change():
    saved = recipe()
    content = saved.content.model_copy(update={"structured_ingredients": [row()]})
    app = open_app()
    app.session_state["pending_batch"] = (0, (), ())
    app.session_state["pending"] = {"content": content, "images": [storage.image_path(saved.images[0]).read_bytes()], "key": "structure-test"}
    app.run()
    next(button for button in app.button if button.label == "Save reviewed recipe").click().run()
    assert not app.exception
    assert storage.list_recipes()[0].content.structured_ingredients == [row()]


def test_changing_original_lines_clears_stale_structure():
    saved = recipe()
    content = saved.content.model_copy(update={"structured_ingredients": [row()]})
    app = open_app()
    app.session_state["pending_batch"] = (0, (), ())
    app.session_state["pending"] = {"content": content, "images": [storage.image_path(saved.images[0]).read_bytes()], "key": "changed-source-test"}
    app.run()
    next(widget for widget in app.text_area if widget.label.startswith("Ingredients")).set_value("1 cup chickpeas, drained")
    next(button for button in app.button if button.label == "Save reviewed recipe").click().run()
    assert not app.exception
    assert not app.error
    newest = storage.list_recipes()[0]
    assert newest.content.ingredients == ["1 cup chickpeas, drained"]
    assert newest.content.structured_ingredients == []
