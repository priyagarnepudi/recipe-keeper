"""Run the production extractor on saved screenshots without changing the library."""
import os
from time import perf_counter

import extraction
import storage as library
from evals.manual.storage import save_run


def create_evaluation(recipe_id):
    recipe = next((recipe for recipe in library.list_recipes() if str(recipe.id) == str(recipe_id)), None)
    if recipe is None:
        raise ValueError("Recipe not found. Refresh the collection.")
    # Snapshot before extraction; corrected recipe content is never model input.
    images = [library.image_path(path).read_bytes() for path in recipe.images]
    model = os.getenv("RECIPE_MODEL", "openai:gpt-4o-mini")
    start = perf_counter()
    output = extraction.extract_recipe(images, recipe.title)
    elapsed = perf_counter() - start
    return save_run(
        recipe_id=recipe.id,
        recipe_title=recipe.title,
        images=images,
        output=output,
        model=model,
        instructions=extraction.INSTRUCTIONS,
        elapsed_seconds=elapsed,
    )
