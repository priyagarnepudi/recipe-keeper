"""Run with uv run streamlit run app.py."""
import os
import uuid

import streamlit as st
from dotenv import load_dotenv
from extraction import extract_recipe
from models import RecipeContent
from ingredient_review import editor as ingredient_editor, parse_review, render_saved_recipe

load_dotenv()
from storage import image_path, list_recipes, save_recipe, validate_image, update_recipe_content

st.set_page_config(page_title="Recipe Keeper", page_icon="🥬", layout="wide")
st.title("Recipe Keeper")
st.write("A home for the recipes you want to cook.")
st.caption("Import screenshots → extract → review → save")
workspace = st.sidebar.radio("Workspace", ["Recipe library", "Meal planner", "What can I cook?", "Evaluations"])
if workspace == "What can I cook?":
    from recipe_finder.app import render
    render()
    st.stop()
if workspace == "Meal planner":
    from meal_planner.app import render
    try:
        render()
    except Exception:
        st.error("Could not load the meal planner. Check access to the data folder and refresh.")
    st.stop()
if workspace == "Evaluations":
    evaluation_type = st.radio("Evaluation type", ["Recipe extraction", "Recipe finder", "Meal planning"], horizontal=True)
    if evaluation_type == "Meal planning":
        from evals.planning import render
    elif evaluation_type == "Recipe finder":
        from evals.finder.app import render
    else:
        from evals.manual.app import render
    try:
        render()
    except Exception:
        st.error("Could not load evaluations. Check access to the data folder and refresh.")
    st.stop()
if "version" not in st.session_state:
    st.session_state.version = 0
if message := st.session_state.pop("saved", None):
    st.success(message)
with st.expander("＋ Add a recipe", expanded=True):
    version = st.session_state.version
    title = st.text_input("Recipe name", max_chars=120, key=f"title_{version}")
    files = st.file_uploader("Select all screenshots for this one recipe", type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True, key=f"files_{version}")
    st.caption("Up to 12 screenshots, 8 MB each. Remove images using × in the uploader.")
    signature = tuple((f.file_id, f.name, f.size) for f in files)
    if signature != st.session_state.get("signature"):
        st.session_state.signature = signature
        st.session_state.order = list(range(len(files)))
    order = st.session_state.get("order", [])
    batch = (version, signature, tuple(order))
    if st.session_state.get("pending_batch") != batch:
        st.session_state.pop("pending", None)
    valid = len(files) <= 12
    if not valid:
        st.error("Choose no more than 12 screenshots.")
    else:
        for position, index in enumerate(order):
            file = files[index]
            try:
                validate_image(file.getvalue())
            except ValueError as error:
                st.error(f"{file.name}: {error}")
                valid = False
                continue
            preview, name, up, down = st.columns([2, 6, 1, 1])
            preview.image(file.getvalue(), width=100)
            name.write(f"{position + 1}. {file.name}")
            if up.button("↑", key=f"up_{version}_{index}", disabled=position == 0, help="Move screenshot up"):
                order[position - 1], order[position] = order[position], order[position - 1]
                st.rerun()
            if down.button("↓", key=f"down_{version}_{index}", disabled=position == len(order) - 1, help="Move screenshot down"):
                order[position + 1], order[position] = order[position], order[position + 1]
                st.rerun()
    if st.button("Save recipe", disabled=not (title.strip() and files and valid), help="Save original screenshots without AI extraction"):
        try:
            recipe = save_recipe(title, [files[i].getvalue() for i in order])
        except ValueError as error:
            st.error(str(error))
        except Exception:
            st.error("Could not save recipe. Check access to the data folder and try again.")
        else:
            st.session_state.version += 1
            st.session_state.saved = f"Saved {recipe.title}."
            st.rerun()
    st.caption("Extracting sends these screenshots to OpenAI and may incur API charges. You will review the result before saving.")
    if not os.getenv("OPENAI_API_KEY"):
        st.info("To enable AI extraction, add OPENAI_API_KEY to your local .env file. See .env.example. Screenshot-only saving still works.")
    if st.button("Extract recipe with AI", type="primary", disabled=not (files and valid and os.getenv("OPENAI_API_KEY"))):
        try:
            with st.spinner("Reading your screenshots…"):
                images = [files[i].getvalue() for i in order]
                content = extract_recipe(images, title)
            st.session_state.pending = {"content": content, "images": images, "key": str(uuid.uuid4())}
            st.session_state.pending_batch = batch
        except ValueError as error:
            st.error(str(error))
        except Exception:
            st.error("Extraction failed. Check your API key, model access, connection, and API balance, then retry. Your screenshots have not been saved or changed.")

if pending := st.session_state.get("pending"):
    content = pending["content"]
    st.subheader("Review the extracted recipe")
    st.write("Check quantities and cooking steps against the original screenshots before saving.")
    for warning in content.warnings:
        st.warning(warning)
    with st.expander("Compare original screenshots"):
        for index, raw in enumerate(pending["images"], 1):
            st.image(raw, caption=f"Screenshot {index}", width=650)
    with st.form(f"review_{pending['key']}"):
        reviewed_title = st.text_input("Recipe title", value=content.title, max_chars=120)
        servings = st.text_input("Servings (leave blank if unknown)", value=content.servings or "")
        ingredients = st.text_area("Ingredients — one per line", value="\n".join(content.ingredients), height=180)
        st.caption("If you change the original ingredient lines above, the structured draft will be cleared. Structure those corrected lines after saving.")
        structured_rows = ingredient_editor(content.structured_ingredients, key=f"new_ingredient_editor_{pending['key']}")
        instructions = st.text_area("Instructions — one step per line", value="\n".join(content.instructions), height=220)
        cuisine = st.text_input("Cuisine (optional)", value=content.cuisine or "")
        tags = st.text_input("Tags — comma separated", value=", ".join(content.tags))
        notes = st.text_area("Source warnings / review notes — one per line", value="\n".join(content.warnings))
        if st.form_submit_button("Save reviewed recipe", type="primary"):
            try:
                def lines(value):
                    return [line.strip() for line in value.splitlines() if line.strip()]
                reviewed = RecipeContent(
                    title=reviewed_title,
                    servings=servings.strip() or None,
                    ingredients=lines(ingredients),
                    structured_ingredients=parse_review(structured_rows, content.ingredients) if structured_rows and lines(ingredients) == content.ingredients else [],
                    instructions=lines(instructions),
                    cuisine=cuisine.strip() or None,
                    tags=[tag.strip() for tag in tags.split(",") if tag.strip()],
                    warnings=lines(notes),
                )
                if pending.get("recipe_id"):
                    update_recipe_content(pending["recipe_id"], reviewed)
                else:
                    save_recipe(reviewed.title, pending["images"], reviewed)
            except ValueError:
                st.error("Check the recipe title and fields before saving.")
            except Exception:
                st.error("Could not save the recipe. Your reviewed draft is still available here.")
            else:
                st.session_state.pop("pending", None)
                st.session_state.version += 1
                st.session_state.saved = f"Saved reviewed recipe: {reviewed.title}."
                st.rerun()
    if st.button("Discard extracted draft"):
        st.session_state.pop("pending", None)
        st.rerun()

st.divider()
st.subheader("Your collection")
query = st.text_input("Search recipe names", placeholder="Find a recipe…")
try:
    recipes = list_recipes()
except Exception:
    st.error("Could not load the library. Check access to the data folder.")
    st.stop()
if not recipes:
    st.info("Your cookbook starts here. Add a name and screenshots above to save your first recipe.")
else:
    shown = [r for r in recipes if query.casefold() in r.title.casefold()]
    st.caption(f"{len(shown)} of {len(recipes)} recipes")
    if not shown:
        st.info("No recipes match that name.")
    for recipe in shown:
        with st.expander(f"{recipe.title} · {len(recipe.images)} screenshot(s)"):
            st.caption(f"Saved {recipe.created_at:%b %d, %Y} · Screenshots in reading order")
            if recipe.content:
                content = recipe.content
                st.write(f"Servings: {content.servings or 'Not specified'} · Cuisine: {content.cuisine or 'Not specified'}")
                if content.tags:
                    st.caption(" · ".join(content.tags))
                st.markdown("**Ingredients**")
                for ingredient in content.ingredients:
                    st.write(f"• {ingredient}")
                st.markdown("**Instructions**")
                for number, step in enumerate(content.instructions, 1):
                    st.write(f"{number}. {step}")
                for warning in content.warnings:
                    st.warning(warning)
                render_saved_recipe(recipe)
            else:
                st.caption("Screenshots only — no extracted recipe content.")
                if st.button("Extract this saved recipe", key=f"extract_{recipe.id}", disabled=not os.getenv("OPENAI_API_KEY")):
                    try:
                        with st.spinner("Reading saved screenshots…"):
                            images = [image_path(path).read_bytes() for path in recipe.images]
                            extracted = extract_recipe(images, recipe.title)
                        st.session_state.pending = {"content": extracted, "images": images, "key": str(uuid.uuid4()), "recipe_id": str(recipe.id)}
                        st.session_state.pending_batch = batch
                        st.rerun()
                    except Exception:
                        st.error("Extraction failed. Check your API settings and that the original screenshots are available, then try again.")
            for index, path in enumerate(recipe.images, 1):
                file = image_path(path)
                if file.is_file():
                    st.image(str(file), caption=f"Screenshot {index}", width=650)
                else:
                    st.warning(f"Screenshot {index} is missing from the data folder.")
