"""Weekly planning UI with optional AI proposals and explicit confirmation."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import streamlit as st

import storage as library
from meal_planner.models import MEALS, MealSlot, WeeklyPlan, week_start
from meal_planner.storage import load_plan, save_plan
from groceries.app import render as render_groceries


def render_recipe(recipe):
    if recipe.content:
        content = recipe.content
        st.caption(f"Servings: {content.servings or 'Not specified'} · Original recipe quantities")
        st.markdown("**Ingredients**")
        for ingredient in content.ingredients:
            st.write(f"• {ingredient}")
        st.markdown("**Instructions**")
        for index, step in enumerate(content.instructions, 1):
            st.write(f"{index}. {step}")
        for warning in content.warnings:
            st.warning(warning)
    else:
        st.caption("Screenshots only — extracted ingredients and instructions are not saved yet.")
    with st.expander("Original screenshots"):
        for index, path in enumerate(recipe.images, 1):
            file = library.image_path(path)
            if file.is_file():
                st.image(str(file), caption=f"Screenshot {index}", width=650)
            else:
                st.warning(f"Screenshot {index} is missing.")


def render():
    st.header("Weekly meal planner")
    st.write("Choose recipes for breakfast, lunch, and dinner. Leave slots empty or repeat recipes. Each appearance counts toward groceries.")
    chosen = st.date_input("Choose any date in the week", value=datetime.now(ZoneInfo("America/Los_Angeles")).date())
    monday = week_start(chosen)
    days = [monday + timedelta(days=index) for index in range(7)]
    st.caption(f"Monday {monday:%b %d, %Y} – Sunday {days[-1]:%b %d, %Y}")
    st.info("Save manual edits before changing weeks or using AI suggestions. Manual planning is free; AI proposals are an optional paid action. Original recipe quantities are preserved.")
    recipes = library.list_recipes()
    by_id = {str(recipe.id): recipe for recipe in recipes}
    saved = load_plan(monday)
    if notice := st.session_state.pop("planning_notice", None):
        st.success(notice)
    from meal_planner.assistant import render as render_assistant
    render_assistant(saved, recipes)
    assigned = {(slot.day, slot.meal): str(slot.recipe_id) for slot in saved.slots}
    if not recipes:
        st.warning("Add recipes in Recipe library first, then return here to plan your week.")
    missing = {key for key in assigned.values() if key not in by_id}
    if missing:
        st.warning("This saved plan references unavailable recipes. Replace or clear those assignments before saving.")
    def recipe_name(key):
        if key == "":
            return "— Empty —"
        recipe = by_id.get(key)
        if recipe is None:
            return f"Unavailable recipe ({key[:8]})"
        duplicates = sum(item.title == recipe.title for item in recipes)
        return recipe.title if duplicates == 1 else f"{recipe.title} ({key[:8]})"
    with st.form(f"weekly_plan_{monday.isoformat()}"):
        selections = []
        for day in days:
            st.subheader(day.strftime("%A · %b %d"))
            columns = st.columns(3)
            for meal, column in zip(MEALS, columns):
                options = ["", *by_id]
                current = assigned.get((day, meal), "")
                if current and current not in options:
                    options.append(current)
                key = column.selectbox(
                    meal, options, index=options.index(current),
                    key=f"plan_{day.isoformat()}_{meal}", format_func=recipe_name,
                )
                if key:
                    selections.append(MealSlot(day=day, meal=meal, recipe_id=key))
        submitted = st.form_submit_button("Save week", type="primary", disabled=not recipes and not saved.slots)
    if submitted:
        try:
            plan = WeeklyPlan(week_start=monday, slots=selections)
            save_plan(plan)
        except ValueError as error:
            st.error(str(error))
        except Exception:
            st.error("Could not save this week. Your selections are still on screen; check access to the data folder and retry.")
        else:
            saved = plan
            assigned = {(slot.day, slot.meal): str(slot.recipe_id) for slot in saved.slots}
            st.success("Week saved. You can refresh or reopen this week later.")
    st.divider()
    st.subheader("Saved plan")
    st.caption("This summary and the recipe details reflect your last saved plan.")
    if not saved.slots:
        st.write("No meals saved for this week yet.")
    else:
        st.dataframe([
            {"Day": day.strftime("%A %b %d"), **{meal: recipe_name(assigned[(day, meal)]) if (day, meal) in assigned else "—" for meal in MEALS}}
            for day in days
        ], hide_index=True)
        st.subheader("Open saved recipe details")
        for recipe_id in dict.fromkeys(str(slot.recipe_id) for slot in saved.slots):
            recipe = by_id.get(recipe_id)
            if recipe:
                with st.expander(recipe_name(recipe_id)):
                    render_recipe(recipe)

    st.divider()
    render_groceries(saved, recipes)
