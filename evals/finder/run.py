"""Preserve fixed inputs, actual outputs and deterministic scores per run."""
import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import storage
from evals.finder.dataset import DATASET_VERSION, cases, catalog
from recipe_finder import agent as finder
from recipe_finder.matching import find_matches, identity


def snapshot(match, keys):
    return {"key": keys.get(str(match.recipe.id), str(match.recipe.id)),
            "recipe_id": str(match.recipe.id), "title": match.recipe.title,
            **{name: getattr(match, name) for name in ["available", "missing", "possible", "uncertain", "assumed", "text_only", "beyond_limit"]}}


def score(case, actual, pantry=None):
    expected, returned = set(case.expected), {item["key"] for item in actual}
    by_key = {item["key"]: item for item in actual}
    checks = {"expected_recipe_set": expected == returned}
    for key, fields in case.states.items():
        for name, lines in fields.items():
            checks[f"{key}.{name}"] = key in by_key and sorted(by_key[key][name]) == sorted(lines)
    if pantry is not None:
        checks["pantry_interpretation"] = {identity(name) for name in pantry} == {identity(name) for name in case.pantry}
    return {
        "passed": all(checks.values()), "checks": checks,
        "recall_at_5": len(expected & returned) / len(expected) if expected else None,
        "precision_at_5": len(expected & returned) / len(returned) if returned else (1.0 if not expected else 0.0),
        "missing_expected": sorted(expected - returned), "unexpected": sorted(returned - expected),
    }


def run_suite(mode="matching", case_ids=None, agent=None):
    if mode not in {"matching", "agent"}:
        raise ValueError("Choose matching or agent mode.")
    dataset, recipes = cases(), catalog()
    selected = [case for case in dataset if case_ids is None or case.id in case_ids]
    if not selected or (case_ids is not None and set(case_ids) != {case.id for case in selected}):
        raise ValueError("Select valid evaluation cases.")
    keys = {str(recipe.id): key for key, recipe in recipes.items()}
    frozen = {"cases": [case.model_dump() for case in dataset], "recipes": {key: recipe.model_dump(mode="json") for key, recipe in recipes.items()}}
    report = {
        "id": str(uuid4()), "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_version": DATASET_VERSION, "dataset_sha256": hashlib.sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest(),
        "mode": mode, "model": os.getenv("RECIPE_MODEL", "openai:gpt-4o-mini") if mode == "agent" else None,
        "agent_instructions": finder.INSTRUCTIONS if mode == "agent" else None,
        "matching_sha256": hashlib.sha256((Path(__file__).parents[2] / "recipe_finder" / "matching.py").read_bytes()).hexdigest(),
        "dataset_snapshot": frozen, "results": [],
    }
    for case in selected:
        start = perf_counter()
        entry = {"case": case.model_dump(), "actual": [], "error_type": None, "tool_calls": [], "input_tokens": None, "output_tokens": None}
        try:
            context = None
            if mode == "matching":
                matches = find_matches(list(recipes.values()), case.pantry, case.assume_basics, case.max_missing)
            else:
                context = finder.suggest_recipes(case.request, list(recipes.values()), case.assume_basics, case.max_missing, agent=agent)
                matches = context.matches
                entry.update(tool_calls=context.tool_calls, input_tokens=context.input_tokens, output_tokens=context.output_tokens, model=context.model_name, pantry=context.pantry)
            entry["actual"] = [snapshot(match, keys) for match in matches]
            entry["scores"] = score(case, entry["actual"], context.pantry if context is not None else None)
        except Exception as error:
            # Do not persist raw provider messages, credentials or exception inputs.
            entry["error_type"] = type(error).__name__
            entry["scores"] = None
        entry["elapsed_seconds"] = round(perf_counter() - start, 3)
        report["results"].append(entry)
    return report


def summarize(report):
    results = report["results"]
    scored = [entry["scores"] for entry in results if entry["scores"] is not None]
    recalls = [score["recall_at_5"] for score in scored if score["recall_at_5"] is not None]
    return {"cases": len(results), "passed": sum(score["passed"] for score in scored),
            "failed": sum(not score["passed"] for score in scored), "errors": len(results) - len(scored),
            "mean_recall_at_5": sum(recalls) / len(recalls) if recalls else None}


def save_report(report):
    folder = storage.DATA / "evaluations" / "finder"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (report["id"] + ".json")
    # Exclusive creation makes run history append-only through this API.
    with path.open("x") as file:
        json.dump(report, file, indent=2)
    return path


def list_reports():
    reports = []
    for path in (storage.DATA / "evaluations" / "finder").glob("*.json"):
        try:
            reports.append(json.loads(path.read_text()))
        except (OSError, ValueError):
            continue
    return sorted(reports, key=lambda report: report["created_at"], reverse=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Free, deterministic recipe-finder development evals.")
    parser.parse_args()
    report = run_suite()
    print(json.dumps(summarize(report), indent=2))
    print("Saved:", save_report(report))
