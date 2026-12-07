"""Editable structured fields alongside read-only original ingredient text."""
import os
import uuid

import streamlit as st

from ingredient_structuring import structure_ingredients
from models import StructuredIngredient, RecipeContent
import storage as library


def editor(items, key):
    rows = [item.model_dump() for item in items]
    if not rows:
        return []
    st.caption("Amounts accept fractions or decimals. For a range, enter both amount and maximum. Blank means unknown. Original text stays unchanged; fresh/canned forms should remain distinct.")
    return st.data_editor(
        rows, key=key, hide_index=True, num_rows="fixed", disabled=["original_text"],
        column_config={
            "original_text": st.column_config.TextColumn("Original text", width="large"),
            "name": st.column_config.TextColumn("Ingredient name"),
            "quantity": st.column_config.TextColumn("Amount"),
            "quantity_max": st.column_config.TextColumn("Maximum (ranges only)"),
            "unit": st.column_config.TextColumn("Unit"),
            "preparation": st.column_config.TextColumn("Preparation"),
            "needs_review": st.column_config.CheckboxColumn("Needs review"),
            "review_note": st.column_config.TextColumn("Review note"),
        },
    )


def parse_review(rows, original_lines):
    items = [StructuredIngredient.model_validate(row) for row in rows]
    if [item.original_text for item in items] != original_lines:
        raise ValueError("Structured rows must match the original ingredient lines.")
    return items


def render_saved_recipe(recipe):
    content = recipe.content
    if not content or not content.ingredients:
        return
    if content.structured_ingredients:
        st.caption(f"Structured ingredients saved · {sum(item.needs_review for item in content.structured_ingredients)} marked for review")
    draft_key = f"ingredient_draft_{recipe.id}"
    if content.structured_ingredients and st.button("Review structured ingredients", key=f"review_structure_{recipe.id}"):
        st.session_state[draft_key] = {"rows": content.structured_ingredients, "source": content.model_dump_json(), "key": str(uuid.uuid4())}
    st.caption("Structure ingredients sends only saved ingredient lines to the AI. API charges apply; review before saving.")
    if st.button("Structure ingredients", key=f"structure_{recipe.id}", disabled=not os.getenv("OPENAI_API_KEY")):
        try:
            with st.spinner("Separating names, quantities, and units…"):
                items = structure_ingredients(content.ingredients)
        except Exception:
            st.error("Could not structure the ingredients. Check API settings and retry. The recipe was not changed.")
        else:
            st.session_state[draft_key] = {"rows": items, "source": content.model_dump_json(), "key": str(uuid.uuid4())}
    draft = st.session_state.get(draft_key)
    if not draft:
        return
    if draft["source"] != content.model_dump_json():
        st.session_state.pop(draft_key, None)
        st.warning("The recipe changed. Start a new ingredient review to avoid saving stale data.")
        return
    st.markdown("**Review proposed structured ingredients**")
    with st.form(f"ingredient_review_{draft['key']}"):
        rows = editor(draft["rows"], key=f"ingredient_editor_{draft['key']}")
        if st.form_submit_button("Save structured ingredients"):
            try:
                current = next((item for item in library.list_recipes() if item.id == recipe.id), None)
                if current is None or current.content.model_dump_json() != draft["source"]:
                    raise ValueError("Recipe changed during review. Refresh and start again.")
                fields = content.model_dump()
                fields["structured_ingredients"] = parse_review(rows, content.ingredients)
                reviewed = RecipeContent.model_validate(fields)
                library.update_recipe_content(recipe.id, reviewed)
            except ValueError as error:
                st.error(str(error))
            except Exception:
                st.error("Could not save the structured ingredients. Your draft is still available.")
            else:
                st.session_state.pop(draft_key, None)
                st.session_state.saved = f"Structured ingredients saved for {recipe.title}."
                st.rerun()
    if st.button("Discard ingredient draft", key=f"discard_structure_{recipe.id}"):
        st.session_state.pop(draft_key, None)
        st.rerun()
