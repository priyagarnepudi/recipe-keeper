import io
from pathlib import Path
import sqlite3
import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest
import storage


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA", tmp_path)


def png(color):
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), color).save(buffer, format="PNG")
    return buffer.getvalue()


def test_group_order_and_persistence():
    images = [png("red"), png("blue")]
    saved = storage.save_recipe(" Curry ", images)
    assert saved.title == "Curry"
    assert storage.list_recipes() == [saved]
    assert [storage.image_path(p).read_bytes() for p in saved.images] == images


@pytest.mark.parametrize("images", [[], [b"invalid"], [b"\x89PNG\r\n\x1a\n"], [b"a" * (8 * 1024 * 1024 + 1)], [png("red")] * 13])
def test_invalid_uploads(images):
    with pytest.raises(ValueError):
        storage.save_recipe("Curry", images)
    assert storage.list_recipes() == []
    assert not (storage.DATA / "images").exists()


def test_blank_title():
    with pytest.raises(ValueError):
        storage.save_recipe("   ", [png("red")])


def test_database_failure_cleans_files(monkeypatch):
    def fail():
        raise sqlite3.OperationalError("test failure")
    monkeypatch.setattr(storage, "connect", fail)
    with pytest.raises(sqlite3.OperationalError):
        storage.save_recipe("Curry", [png("red")])
    assert list((storage.DATA / "images").iterdir()) == []


def test_path_traversal():
    with pytest.raises(ValueError):
        storage.image_path("/images/../../secret")


def test_empty_ui():
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run()
    assert not app.exception
    assert app.button[0].label == "Save recipe"
    assert app.button[0].disabled
    assert any("Your cookbook starts here" in item.value for item in app.info)


def test_search_ui():
    storage.save_recipe("Curry", [png("red")])
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py").run()
    assert not app.exception
    app.text_input[1].set_value("oats").run()
    assert any("No recipes match" in item.value for item in app.info)
