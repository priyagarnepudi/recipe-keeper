import io
import sqlite3
from pathlib import Path
from contextlib import nullcontext

import pytest
from PIL import Image
from pydantic_ai import BinaryContent
from pydantic_ai.models.test import TestModel
from pydantic_ai import models as ai_models
from streamlit.testing.v1 import AppTest

import extraction
import storage
from models import RecipeContent


def screenshot():
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "green").save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def no_paid_requests(monkeypatch):
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)
    monkeypatch.setattr(extraction, "configure_observability", lambda: None)
    monkeypatch.setattr(extraction.logfire, "span", lambda *args, **kwargs: nullcontext())


def test_multimodal_structured_output():
    expected = RecipeContent(title="Chickpeas", ingredients=["1 cup chickpeas"], instructions=["Heat chickpeas."], warnings=["Servings not visible."])
    model = TestModel(custom_output_args=expected.model_dump())
    agent = extraction.create_agent(model)
    raw = screenshot()
    class CapturingAgent:
        def run_sync(self, prompt, **kwargs):
            self.prompt = prompt
            self.limits = kwargs["usage_limits"]
            return agent.run_sync(prompt, **kwargs)
    capture = CapturingAgent()
    result = extraction.extract_recipe([raw, raw], agent=capture)
    assert result == expected
    assert len(capture.prompt) == 3
    assert [part.data for part in capture.prompt[1:]] == [raw, raw]
    assert all(isinstance(part, BinaryContent) for part in capture.prompt[1:])
    assert capture.limits.request_limit == 3


def test_no_key_fails_without_network(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        extraction.extract_recipe([screenshot()])


def test_migration_and_review_persistence(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)
    with sqlite3.connect(tmp_path / "recipes.sqlite3") as db:
        db.execute("CREATE TABLE recipes (id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL, images TEXT NOT NULL)")
    content = RecipeContent(title="Reviewed curry", ingredients=["2 cups chickpeas"], instructions=["Simmer."], warnings=["Time missing."])
    saved = storage.save_recipe(content.title, [screenshot()], content)
    assert storage.list_recipes()[0] == saved
    assert storage.list_recipes()[0].content.ingredients == ["2 cups chickpeas"]


def test_review_screen_saves_user_corrections(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run()
    app.session_state["pending_batch"] = (0, (), ())
    app.session_state["pending"] = {"content": RecipeContent(title="Curry", ingredients=["1 cup peas"], warnings=["Check amount"]), "images": [screenshot()], "key": "test"}
    app.run()
    assert not app.exception
    title = next(widget for widget in app.text_input if widget.label == "Recipe title")
    title.set_value("Corrected curry")
    ingredient = next(widget for widget in app.text_area if widget.label.startswith("Ingredients"))
    ingredient.set_value("2 cups peas")
    next(button for button in app.button if button.label == "Save reviewed recipe").click().run()
    assert not app.exception
    saved = storage.list_recipes()[0]
    assert saved.title == "Corrected curry"
    assert saved.content.ingredients == ["2 cups peas"]
    assert saved.content.warnings == ["Check amount"]


def test_update_existing_recipe_keeps_images(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)
    saved = storage.save_recipe("Curry", [screenshot()])
    content = RecipeContent(title="Reviewed curry", ingredients=["2 cups peas"])
    storage.update_recipe_content(saved.id, content)
    recipes = storage.list_recipes()
    assert len(recipes) == 1
    assert recipes[0].id == saved.id
    assert recipes[0].images == saved.images
    assert recipes[0].content == content
