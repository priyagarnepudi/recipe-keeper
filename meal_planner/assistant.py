"""Review and confirm AI proposals; model tools never persist plans."""
import os

import streamlit as st

from groceries.storage import load_preferences
from meal_planner.agent import propose_meals
from meal_planner.proposal import accept_proposal, fingerprint
from monitoring import list_events
from recipe_finder.matching import searchable


def render(saved, recipes):
    monday = saved.week_start
    key = f"planning_draft_{monday}"
    preferences = load_preferences(monday)
    with st.expander("Suggest meals with AI"):
        st.write("Ask for meals to fill empty slots in this week. Review the proposal and grocery preview before saving.")
        st.caption("Uses the saved plan and this week's saved pantry. Save any manual edits first. Update pantry names in Weekly grocery list before requesting meals; typed stock changes are not saved automatically.")
        st.write("Saved pantry: " + (", ".join(preferences.pantry_ingredients) or "No pantry names saved; recipes can still be suggested."))
        with st.form(f"planning_request_{monday}"):
            request = st.text_area("Meal planning request", placeholder="Suggest three different dinners in empty slots, using my saved pantry where possible.", max_chars=2000)
            st.caption("Sends your request, saved plan/pantry and tool-returned recipe details to OpenAI. API charges apply. Suggestions keep original recipe quantities; no scaling or leftovers are calculated.")
            submitted = st.form_submit_button("Generate meal proposal", disabled=not os.getenv("OPENAI_API_KEY") or not any(searchable(recipe) for recipe in recipes))
        if submitted:
            st.session_state.pop(key, None)
            try:
                with st.spinner("Searching recipes and checking the proposed week…"):
                    st.session_state[key] = propose_meals(request, saved, recipes, preferences)
            except ValueError as error:
                st.error(str(error))
            except Exception:
                st.error("Planning could not complete. Your saved week is unchanged. Check API access, balance and connection, then retry explicitly.")
        draft = st.session_state.get(key)
        if draft:
            stale = draft["baseline"] != fingerprint(saved, recipes, preferences)
            st.write("Request: " + draft["request"])
            st.write(draft["proposal"].summary)
            if stale:
                st.warning("Saved inputs changed. Generate a new proposal before saving.")
            by_id = {recipe.id: recipe for recipe in recipes}
            additions = draft["proposal"].additions
            if additions:
                st.dataframe([{"Day": slot.day.isoformat(), "Meal": slot.meal, "Recipe": by_id[slot.recipe_id].title if slot.recipe_id in by_id else "Unavailable recipe"} for slot in additions], hide_index=True)
                st.markdown("**Grocery preview for the whole proposed week**")
                st.json(draft["preview"])
                st.caption("Already-have items still need a quantity check. Existing assignments are preserved; any unsaved manual selections are not part of this proposal.")
                if st.button("Save proposed meals", key=f"accept_plan_{monday}", disabled=stale):
                    try:
                        accept_proposal(draft)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.session_state.pop(key, None)
                        for widget_key in list(st.session_state):
                            if widget_key.startswith("plan_"):
                                st.session_state.pop(widget_key, None)
                        st.session_state.planning_notice = "Proposed meals saved. Review the updated weekly grocery list below."
                        st.rerun()
            else:
                st.info("No meals proposed. Refine the request or save more complete recipes.")
            if st.button("Discard proposal", key=f"discard_plan_{monday}"):
                st.session_state.pop(key, None)
                st.rerun()
        with st.expander("Recent planning activity"):
            st.caption("Local records contain tool names, timing, status and known usage; prompts, recipe content and credentials are not stored here. Remote Logfire traces require a configured token.")
            events = list_events()
            if events:
                st.json(events)
            else:
                st.caption("No planning activity recorded yet.")
