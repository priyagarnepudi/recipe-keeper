"""Recipe persistence, independent of the interface."""
import io
import json
import os
import shutil
import sqlite3
import warnings
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from PIL import Image, UnidentifiedImageError
from models import Recipe, RecipeDraft, RecipeContent

DATA = Path(os.environ.get("RECIPE_DATA_DIR", str(Path(__file__).parent / "data")))


@contextmanager
def connect():
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATA / "recipes.sqlite3")
    db.row_factory = sqlite3.Row
    try:
        db.execute("CREATE TABLE IF NOT EXISTS recipes (id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL, images TEXT NOT NULL)")
        columns = {row[1] for row in db.execute("PRAGMA table_info(recipes)")}
        if "content" not in columns:
            db.execute("ALTER TABLE recipes ADD COLUMN content TEXT")
        with db:
            yield db
    finally:
        db.close()


def validate_image(raw: bytes) -> str:
    if not raw or len(raw) > 8 * 1024 * 1024:
        raise ValueError("Each screenshot must be nonempty and no larger than 8 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as image:
                extension = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}.get(image.format)
                if extension is None:
                    raise ValueError("Use PNG, JPEG, or WebP screenshots.")
                image.verify()
        return extension
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ValueError("Screenshot is damaged or too large to display.") from error


def save_recipe(title: str, images: list[bytes], content: RecipeContent | None = None) -> Recipe:
    draft = RecipeDraft(title=title)
    if not 1 <= len(images) <= 12:
        raise ValueError("Choose between 1 and 12 screenshots.")
    extensions = [validate_image(raw) for raw in images]
    recipe_id = uuid4()
    folder = DATA / "images" / str(recipe_id)
    paths = [f"/images/{recipe_id}/{index:02d}.{extension}" for index, extension in enumerate(extensions, 1)]
    recipe = Recipe(id=recipe_id, title=draft.title, created_at=datetime.now(timezone.utc), images=paths, content=content)
    folder.mkdir(parents=True)
    try:
        for path, raw in zip(paths, images):
            (folder / Path(path).name).write_bytes(raw)
        with connect() as db:
            db.execute("INSERT INTO recipes (id, title, created_at, images, content) VALUES (?, ?, ?, ?, ?)", (str(recipe.id), recipe.title, recipe.created_at.isoformat(), json.dumps(paths), content.model_dump_json() if content else None))
    except Exception:
        shutil.rmtree(folder)
        raise
    return recipe


def list_recipes() -> list[Recipe]:
    with connect() as db:
        rows = db.execute("SELECT * FROM recipes ORDER BY created_at DESC").fetchall()
    return [Recipe(**dict(row, images=json.loads(row["images"]), content=RecipeContent.model_validate_json(row["content"]) if row["content"] else None)) for row in rows]


def image_path(path: str) -> Path:
    resolved = (DATA / path.lstrip("/")).resolve()
    if not resolved.is_relative_to((DATA / "images").resolve()):
        raise ValueError("Invalid screenshot path.")
    return resolved



def update_recipe_content(recipe_id, content: RecipeContent) -> None:
    """Attach reviewed extraction to an existing recipe without duplicating images."""
    with connect() as db:
        result = db.execute(
            "UPDATE recipes SET title=?, content=? WHERE id=?",
            (content.title, content.model_dump_json(), str(recipe_id)),
        )
        if result.rowcount != 1:
            raise ValueError("Recipe no longer exists. Refresh the collection.")
