"""Typed pantry search; display only deterministic tool results."""
import streamlit as st
from datetime import datetime
from zoneinfo import ZoneInfo

from recipe_finder.agent import suggest_recipes
from recipe_finder.matching import searchable, clean
from storage import list_recipes
from groceries.pantry import save_pantry
from meal_planner.models import week_start


def render():
    st.header("What can I cook?")
    st.write("Tell me which ingredients you have, and I’ll look through your saved recipes.")
    recipes = list_recipes()
    ready = sum(searchable(recipe) for recipe in recipes)
    st.caption(f"{ready} of {len(recipes)} recipes are searchable. Saved ingredient text can provide partial matches; structured ingredients improve precision.")
    if ready < len(recipes):
        with st.expander("Recipes needing preparation"):
            for recipe in recipes:
                if not searchable(recipe):
                    st.write(f"• {recipe.title}: extract and save its ingredients and instructions in Recipe library.")
    st.caption("This checks ingredient availability, not quantities or allergy safety. Matching preserves ingredient forms; no substitutions are assumed.")
    with st.form("pantry_search"):
        request = st.text_area("Ingredients I have", placeholder="I have chickpeas, tomatoes, onions and spinach.", max_chars=2000)
        basics = st.checkbox("Assume salt, spices, oils and cooking water are available", value=False)
        max_missing = st.number_input("Preferred maximum missing or unmatched ingredients", min_value=0, max_value=10, value=3)
        st.caption("Closest partial matches can still appear above this limit, clearly marked for review.")
        st.caption("Finding recipes sends your request and matching recipe ingredient details to OpenAI and may incur API charges. It does not change your recipes or meal plan.")
        submitted = st.form_submit_button("Find recipes", disabled=not ready)
    if submitted:
        st.session_state.pop("pantry_results", None)
        try:
            with st.spinner("Checking your recipe collection…"):
                result = suggest_recipes(request, recipes, basics, max_missing)
            st.session_state.pantry_results = result
        except ValueError as error:
            st.error(str(error))
        except Exception:
            st.error("Recipe search failed. Check your API key, connection and API balance, then try again.")
    result = st.session_state.get("pantry_results")
    if result is None:
        return
    st.subheader("Search results")
    st.write("Search request: " + result.request)
    st.write("Ingredients understood: " + ", ".join(result.pantry))
    if "ggs" in {clean(name) for name in result.pantry}:
        st.info("Spelling correction used for matching: ggs → eggs.")
    st.caption(f"Check this interpretation, especially ingredients you said you don’t have. Pantry basics: {'assumed available' if result.assume_basics else 'not assumed'}. Preferred missing/unmatched limit: {result.max_missing}.")
    with st.expander("Use these ingredients for this week's groceries"):
        chosen = st.date_input("Pantry week — choose any date", value=datetime.now(ZoneInfo("America/Los_Angeles")).date())
        monday = week_start(chosen)
        st.caption(f"Replaces the pantry for the week starting {monday:%b %d, %Y} with the ingredients understood above. Check the list first. Pantry-basics assumptions are not copied; use the grocery exclusion controls for those.")
        if st.button("Save these ingredients as pantry"):
            try:
                save_pantry(monday, result.pantry)
            except ValueError:
                st.error("Could not save pantry names. Edit them in Meal planner instead.")
            else:
                st.success("Pantry saved. Open Meal planner for this week to see To buy and Already have—check quantity.")
    if not result.matches:
        st.info("No ingredient overlap found in your saved recipes. Try other ingredients or add more recipes.")
    for match in result.matches:
        status = "Partial match — check ingredients" if (match.uncertain or match.possible) else (f"Missing {len(match.missing)} ingredient(s)" if match.missing else "All listed ingredients available — check quantities")
        with st.expander(f"{match.recipe.title} · {status}", expanded=True):
            if match.beyond_limit:
                st.info("Closest partial match: above your preferred missing/unmatched limit.")
            if match.text_only:
                st.caption("Matched against saved ingredient text. Ingredient forms and amounts still need checking; no structured data was changed.")
            for label, lines in [("You have", match.available), ("Possible pantry matches — check form and quantity", match.possible), ("You still need", match.missing), ("Assumed pantry basics", match.assumed), ("Not matched or uncertain — check what you need", match.uncertain)]:
                if lines:
                    st.markdown(f"**{label}**")
                    for line in lines:
                        st.write("• " + line)
            content = match.recipe.content
            for warning in content.warnings:
                st.warning(warning)
            st.caption("Saved recipe · " + str(match.recipe.id)[:8] + (f" · Servings: {content.servings}" if content.servings else ""))
            st.markdown("**Saved instructions**")
            for index, step in enumerate(content.instructions, 1):
                st.write(f"{index}. {step}")
    st.caption("Results are a snapshot of the last search. Search again after changing recipes or pantry ingredients.")
