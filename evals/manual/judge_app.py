"""Explicit paid judging actions and human/judge agreement display."""
import os

import streamlit as st

from evals.manual import judge
from evals.manual.judge_storage import latest_attempts, list_attempts
from evals.manual.metrics import compare


def render_summary(runs):
    st.subheader("LLM judge comparison")
    model = judge.model_name()
    latest = latest_attempts(model, judge.JUDGE_VERSION)
    pending = [run for run in runs if run["label"] is not None and (run["id"] not in latest or latest[run["id"]]["error"])]
    st.caption(f"Judge: {model} · {judge.JUDGE_VERSION}. It sees original screenshots and AI output, never your labels or comments. No recipe re-extraction is needed.")
    st.caption(f"{len(pending)} labelled runs need judging. This sends preserved screenshots and outputs to OpenAI; API charges apply. Each run allows up to 3 model requests. Refreshing and labeling do not call the judge.")
    if st.button("Judge unjudged labelled runs", disabled=not (pending and os.getenv("OPENAI_API_KEY"))):
        progress = st.progress(0.0)
        failures = 0
        for index, run in enumerate(pending, 1):
            try:
                judge.judge_run(run["id"])
            except Exception:
                failures += 1
            progress.progress(index / len(pending), text=f"Judged {index} of {len(pending)}")
        latest = latest_attempts(model, judge.JUDGE_VERSION)
        if failures:
            st.error(f"{failures} attempts could not be saved. Check storage before retrying.")
    report = compare(runs, latest)
    st.caption(f"Compared: {report['compared']} · Pending: {report['pending']} · Judge errors: {report['errors']} · Unlabelled: {report['unlabelled']}")
    if report["errors"]:
        st.warning("Judge failures are excluded from agreement scores, not labelled Bad. Use the button above to retry failed runs; charges can apply again.")
    def percent(value):
        return "N/A" if value is None else f"{value:.1%}"
    columns = st.columns(3)
    for column, label, key in zip(columns, ["Agreement accuracy", "Bad-case precision", "Bad-case recall"], ["accuracy", "bad_precision", "bad_recall"]):
        column.metric(label, percent(report[key]))
    st.caption("Bad is the positive class. N/A means there are no relevant cases to calculate the metric. Scores measure agreement with your current labels, not proven correctness. This small dataset is for judge development, not a held-out benchmark.")
    if report["compared"]:
        st.dataframe([
            {"Human label": "Good", "Judge Good": report["tn"], "Judge Bad": report["fp"]},
            {"Human label": "Bad", "Judge Good": report["fn"], "Judge Bad": report["tp"]},
        ], hide_index=True)
        with st.expander(f"Disagreements ({len(report['disagreements'])})"):
            if not report["disagreements"]:
                st.write("No disagreements among the compared runs.")
            for pair in report["disagreements"]:
                st.write(f"{pair['recipe']} · {pair['run_id'][:8]} — You: {pair['human']} / Judge: {pair['judge']}")
                st.write(pair["reasoning"])


def render_verdict(run):
    st.subheader("Judge verdict for this run")
    latest = latest_attempts(judge.model_name(), judge.JUDGE_VERSION).get(run["id"])
    if latest:
        if latest["error"]:
            if latest["error"] == "EvidenceValidationError":
                st.warning("The judge cited an extraction quote or screenshot number that failed validation. No quality verdict was assigned. Inspect the source, then rejudge if needed.")
            else:
                st.warning(f"Judge failed ({latest['error']}). No quality verdict was assigned.")
        else:
            result = latest["verdict"]
            st.write(f"**{result['label'].title()}** — {result['reasoning']}")
            for index, issue in enumerate(result.get("issues", []), 1):
                if isinstance(issue, str):
                    st.write(f"• {issue}")
                    continue
                st.markdown(f"**Issue {index}: {issue['category'].replace('_', ' ')}**")
                for evidence in issue["source_evidence"]:
                    st.write(f"Screenshot {evidence['screenshot_number']} — {evidence['quote']}")
                st.write(f"Extraction field: {issue['extraction_field']}")
                if issue["extraction_quote"]:
                    st.write(f"Extraction text: {issue['extraction_quote']}")
                else:
                    st.write(f"Absent content: {issue['absence_description']}")
                st.write(issue["explanation"])
        if latest["error"]:
            diagnostic = latest.get("diagnostics")
            with st.expander("Failure diagnostics", expanded=True):
                if diagnostic:
                    st.write(diagnostic["summary"])
                    for detail in diagnostic["validation_details"]:
                        st.write(f"{detail['field']}: {detail['rule']}")
                    st.caption("Error chain: " + " → ".join(diagnostic["error_chain"]))
                    if not diagnostic["validation_details"]:
                        st.caption("No field-level validation details were available for this failure.")
                else:
                    st.caption("This earlier attempt predates diagnostics. Its detailed cause cannot be recovered. A new judge attempt may capture it; charges apply.")
        st.caption(f"{latest['created_at']} · {latest['elapsed']:.1f}s · Tokens in/out: {latest['input_tokens'] if latest['input_tokens'] is not None else 'unknown'}/{latest['output_tokens'] if latest['output_tokens'] is not None else 'unknown'}")
    else:
        st.caption("No verdict for the configured judge model/version yet.")
    if st.button("Judge / rejudge this run", key=f"judge_{run['id']}", disabled=not os.getenv("OPENAI_API_KEY")):
        try:
            with st.spinner("Checking the preserved evidence…"):
                judge.judge_run(run["id"])
        except Exception:
            st.error("Could not save the judge attempt. Check storage and retry.")
        else:
            st.rerun()
    st.caption("v2 requires structured evidence. Extraction quotes and screenshot numbers are checked automatically; source quotes and absence claims still need your review.")
    st.caption("This is a paid judge call. Previous attempts are retained; the comparison uses the latest attempt for this model/version.")
    with st.expander("Judge attempt history"):
        for attempt in list_attempts():
            if attempt["run_id"] == run["id"]:
                st.write({key: attempt[key] for key in ["created_at", "model", "version", "verdict", "error", "diagnostics"]})
