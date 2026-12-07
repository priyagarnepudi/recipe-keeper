"""Manual Good/Bad labeling, following the course review workflow."""
import os

import streamlit as st

import storage as library
from evals.manual.run import create_evaluation
from evals.manual.judge_app import render_summary, render_verdict
from evals.manual.storage import get_images, list_runs, save_label

RUBRIC = """
**Good:** all readable ingredients, quantities, units, and essential cooking steps
are preserved. Missing or unreadable information is flagged instead of guessed.
Equivalent wording is fine. Cuisine and tag preferences do not determine this label.

**Bad:** an ingredient, quantity, unit, or essential instruction is omitted or
changed, or missing cooking information is invented. Add a comment describing it.

**Not labelled:** you have not reviewed it yet, or cannot read the source well enough.
"""


def render():
    st.header("Extraction evaluations")
    st.write("Judge original AI outputs against their screenshots. Your recipe library stays unchanged.")
    with st.expander("Labeling rules", expanded=True):
        st.markdown(RUBRIC)
    with st.expander("Create an evaluation run", expanded=True):
        recipes = library.list_recipes()
        if not recipes:
            st.info("Save a recipe in Recipe library first.")
        else:
            recipe_by_id = {str(recipe.id): recipe for recipe in recipes}
            selected = st.selectbox("Recipe to evaluate", list(recipe_by_id), key="eval_source_recipe", format_func=lambda key: recipe_by_id[key].title)
            st.caption("This runs a fresh extraction on the saved screenshots and sends them to OpenAI. API charges apply. Existing corrected content is not used as the expected answer.")
            if not os.getenv("OPENAI_API_KEY"):
                st.info("Add OPENAI_API_KEY to .env to create a run. Existing runs can still be labelled.")
            if st.button("Run extraction for evaluation", type="primary", disabled=not os.getenv("OPENAI_API_KEY")):
                try:
                    with st.spinner("Extracting and preserving the original result…"):
                        run_id = create_evaluation(selected)
                except Exception:
                    st.error("Could not create an evaluation. Check the screenshots, API configuration, and storage. A retry starts a new extraction and can incur another API charge.")
                else:
                    st.session_state.eval_next_id = run_id
                    st.session_state.eval_notice = "New evaluation saved. Compare it with the screenshots, then label it below."
                    st.rerun()
    if notice := st.session_state.pop("eval_notice", None):
        st.success(notice)
    runs = list_runs()
    if not runs:
        st.info("No evaluation runs yet. Create one above to start labeling.")
        return
    labeled = sum(run["label"] is not None for run in runs)
    st.progress(labeled / len(runs), text=f"{labeled} of {len(runs)} runs labelled")
    st.caption("Human labels remain your reference decisions; judge results are stored separately.")
    render_summary(runs)
    by_id = {run["id"]: run for run in runs}
    if next_id := st.session_state.pop("eval_next_id", None):
        st.session_state.eval_selected = next_id
    if st.session_state.get("eval_selected") not in by_id:
        st.session_state.eval_selected = runs[0]["id"]
    selected_id = st.selectbox(
        "Evaluation run", list(by_id), key="eval_selected",
        format_func=lambda key: f"{by_id[key]['recipe_title']} · {by_id[key]['created_at'][:19]} · {by_id[key]['label'] or 'Not labelled'} · {key[:8]}",
    )
    run = by_id[selected_id]
    st.caption(f"Model: {run['model']} · Extraction: {run['elapsed_seconds']:.1f}s · Rubric: {run['rubric_version']}")
    originals, answer = st.columns(2)
    with originals:
        st.subheader("Original screenshots")
        for number, raw in enumerate(get_images(selected_id), 1):
            st.image(raw, caption=f"Screenshot {number}", width="stretch")
    with answer:
        st.subheader("Original AI output — read only")
        output = run["output"]
        st.write(output["title"])
        st.write(f"Servings: {output.get('servings') or 'Not specified'}")
        st.markdown("**Ingredients**")
        for line in output["ingredients"]:
            st.write(f"• {line}")
        st.markdown("**Instructions**")
        for number, step in enumerate(output["instructions"], 1):
            st.write(f"{number}. {step}")
        st.markdown("**Missing-information warnings**")
        if not output["warnings"]:
            st.caption("No warnings returned.")
        for warning in output["warnings"]:
            st.warning(warning)
        with st.expander("Full output and extraction instructions"):
            st.json(output)
            st.code(run["instructions"], language=None)
    render_verdict(run)
    with st.form(f"label_{selected_id}"):
        choices = ["Not labelled", "Good", "Bad"]
        decision = st.radio("Your judgment", choices, index={None: 0, "good": 1, "bad": 2}[run["label"]])
        comment = st.text_area("Comment (required for Bad)", value=run["comment"], max_chars=4000)
        save = st.form_submit_button("Save label")
        advance = st.form_submit_button("Save label & next")
    if save or advance:
        label = {"Not labelled": None, "Good": "good", "Bad": "bad"}[decision]
        if label == "bad" and not comment.strip():
            st.error("Add a comment explaining what is wrong before saving a Bad label.")
            return
        try:
            save_label(selected_id, label, comment)
        except Exception:
            st.error("Could not save the label. Your inputs are still available; try again.")
            return
        st.session_state.eval_notice = "Label saved."
        if advance:
            position = list(by_id).index(selected_id)
            remaining = runs[position + 1:] + runs[:position]
            next_run = next((item for item in remaining if item["label"] is None), None)
            if next_run:
                st.session_state.eval_next_id = next_run["id"]
            else:
                st.session_state.eval_notice = "Label saved. No other unlabelled runs remain."
        st.rerun()
