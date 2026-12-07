"""Explicit-run eval viewer: no model calls on refresh or navigation."""
import json
import os

import streamlit as st

from evals.finder.dataset import cases
from evals.finder.run import list_reports, run_suite, save_report, summarize


def render():
    st.header("Recipe finder evaluations")
    st.write("Compare fixed requests with expected recipes and ingredient classifications.")
    st.info("Development set: these hand-authored sample recipes include cases used to improve the matcher. Passing is regression evidence, not a held-out accuracy estimate. Your recipe library is not changed.")
    st.caption("Recall@5: fraction of expected recipes found in the first five results. Precision@5: fraction of returned recipes in the expected set. A case passes only when the recipe set and all specified ingredient checks pass; agent mode also checks pantry interpretation. Errors count separately.")
    with st.expander("Inspect the fixed cases"):
        for case in cases():
            st.write(f"**{case.id}** — {case.purpose}")
            st.write(case.request)
            st.caption("Expected recipe keys: " + (", ".join(case.expected) or "none"))
            st.json(case.model_dump())
    if st.button("Run free matching evals"):
        report = run_suite()
        save_report(report)
        st.session_state.finder_eval_selected = report["id"]
        st.success("Matching results saved. No model calls were made.")
    with st.expander("Optional paid agent evaluation"):
        selected = st.selectbox("Agent evaluation case", [case.id for case in cases()])
        st.caption("Runs ONE case through the real recipe-finder agent. Sends the fixed request and matching sample recipe details to OpenAI. API charges apply; bounded retries can make several model requests. Model: " + os.getenv("RECIPE_MODEL", "openai:gpt-4o-mini"))
        if st.button("Run selected agent eval (paid)", disabled=not os.getenv("OPENAI_API_KEY")):
            with st.spinner("Running the agent on the selected case…"):
                report = run_suite("agent", [selected])
                save_report(report)
                st.session_state.finder_eval_selected = report["id"]
            st.success("Agent attempt saved. Review its result or error below.")
    reports = list_reports()
    if not reports:
        st.info("No finder evaluations yet. Start with the free matching evals.")
        return
    by_id = {report["id"]: report for report in reports}
    if st.session_state.get("finder_eval_selected") not in by_id:
        st.session_state.finder_eval_selected = reports[0]["id"]
    selected_id = st.selectbox("Finder evaluation run", list(by_id), key="finder_eval_selected", format_func=lambda key: f"{by_id[key]['created_at'][:19]} · {by_id[key]['mode']} · {key[:8]}")
    report = by_id[selected_id]
    summary = summarize(report)
    cols = st.columns(4)
    for col, label, key in zip(cols, ["Cases", "Passed", "Failed", "Errors"], ["cases", "passed", "failed", "errors"]):
        col.metric(label, summary[key])
    recall = summary["mean_recall_at_5"]
    st.caption(f"Mean recall@5 (scored cases with expected recipes): {recall:.0%}" if recall is not None else "Mean recall@5: N/A")
    st.caption(f"Dataset: {report['dataset_version']} · Mode: {report['mode']} · Model: {report['model'] or 'no model'}")
    for entry in report["results"]:
        score = entry["scores"]
        label = "ERROR" if score is None else ("PASS" if score["passed"] else "FAIL")
        with st.expander(f"{entry['case']['id']} · {label}", expanded=label != "PASS"):
            st.write(entry["case"]["request"])
            st.write("Expected: " + (", ".join(entry["case"]["expected"]) or "none"))
            st.write("Returned: " + (", ".join(item["key"] for item in entry["actual"]) or "none"))
            if entry["error_type"]:
                st.error("Execution error: " + entry["error_type"] + ". No quality score assigned. Check configuration or retry explicitly; another agent run may incur charges.")
            st.json(entry)
    st.download_button("Download finder evaluation report", data=json.dumps(report, indent=2), file_name=f"finder-{report['id']}.json", mime="application/json")
