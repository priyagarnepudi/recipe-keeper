"""Create a separate, repeatable demo collection without private screenshots."""
import argparse
import io
from pathlib import Path

from PIL import Image, ImageDraw

import storage
from models import RecipeContent, StructuredIngredient


def demo_contents():
    specs = [
        ("Scrambled eggs", [("2 eggs", "eggs", "2", None), ("1 teaspoon butter", "butter", "1", "tsp"), ("1/4 teaspoon salt", "salt", "1/4", "tsp")], ["Beat eggs with salt.", "Melt butter over medium-low heat.", "Add eggs and stir gently until set."], ["Breakfast"]),
        ("Tomato pasta", [("200 grams pasta", "pasta", "200", "g"), ("2 tomatoes", "tomatoes", "2", None), ("1 onion", "onion", "1", None), ("1 tablespoon olive oil", "olive oil", "1", "tbsp")], ["Cook pasta according to its package instructions.", "Chop onion and tomatoes. Cook onion in oil until softened, then add tomatoes and simmer until softened.", "Drain pasta and toss with the tomato mixture."], ["Lunch", "Dinner"]),
        ("Chickpea spinach skillet", [("1 cup cooked chickpeas", "cooked chickpeas", "1", "cup"), ("2 cups spinach", "spinach", "2", "cup"), ("1 tomato", "tomato", "1", None), ("1 tablespoon olive oil", "olive oil", "1", "tbsp")], ["Chop tomato and cook in oil until softened.", "Stir in cooked chickpeas and heat through.", "Add spinach and stir until wilted."], ["Lunch", "Dinner"]),
        ("Cottage cheese pasta", [("200 grams pasta", "pasta", "200", "g"), ("1 cup cottage cheese", "cottage cheese", "1", "cup"), ("2 tomatoes", "tomatoes", "2", None), ("1 tablespoon olive oil", "olive oil", "1", "tbsp")], ["Cook pasta according to its package instructions.", "Chop tomatoes and cook in olive oil until softened.", "Blend cottage cheese until smooth, then stir into the tomatoes over low heat.", "Drain pasta, toss with sauce and heat gently."], ["Lunch", "Dinner"]),
    ]
    return [RecipeContent(title=title, servings="2", ingredients=[row[0] for row in rows],
                          structured_ingredients=[StructuredIngredient(original_text=line, name=name, quantity=quantity, unit=unit, needs_review=False) for line, name, quantity, unit in rows],
                          instructions=steps, tags=tags, warnings=["Hand-authored demonstration recipe; source image is a demo card, not an extracted screenshot."])
            for title, rows, steps, tags in specs]


def seed(folder):
    folder = Path(folder).resolve()
    production = (Path(__file__).parent / "data").resolve()
    if folder == production:
        raise ValueError("Choose a separate demo directory, such as data/demo. The normal data root is not a demo destination.")
    marker = folder / "demo-seed-v1.txt"
    if folder.exists() and any(folder.iterdir()) and not marker.exists():
        raise ValueError("Demo destination must be empty or already marked as this demo collection.")
    folder.mkdir(parents=True, exist_ok=True)
    marker.write_text("Recipe Keeper hand-authored demo collection v1\n")
    old = storage.DATA
    storage.DATA = folder
    try:
        existing = {recipe.title for recipe in storage.list_recipes()}
        image = Image.new("RGB", (480, 160), "#EEF0E6")
        ImageDraw.Draw(image).text((30, 60), "Recipe Keeper: hand-authored demo data", fill="#283E31")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        for content in demo_contents():
            if content.title not in existing:
                storage.save_recipe(content.title, [buffer.getvalue()], content)
    finally:
        storage.DATA = old
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="data/demo")
    args = parser.parse_args()
    print("Demo recipes ready in", seed(args.data_dir))
