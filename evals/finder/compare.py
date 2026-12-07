"""Reproducible retrieval comparison on the fixed finder development set.

Only ingredient matching varies. Candidate eligibility, uncertainty handling,
pantry assumptions, preferred-limit fallback, ranking and top-five cutoff stay
the same. Baselines compare complete structured names or complete original lines.
No model, live user library, or production matching configuration is changed.
"""
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from evals.finder.dataset import DATASET_VERSION, cases, catalog
from evals.finder.run import score, snapshot
from groceries.preferences import category_for
from recipe_finder.matching import Match, clean, find_matches, identity, searchable


def exact_matches(recipes, pantry, assume_basics=False, max_missing=3, *, aliases=False):
    normalize = identity if aliases else clean
    names = {normalize(name) for name in pantry}
    results = []
    for recipe in recipes:
        if not searchable(recipe):
            continue
        match = Match(recipe, text_only=not bool(recipe.content.structured_ingredients))
        if match.text_only:
            for line in recipe.content.ingredients:
                # Full original line, not a substring or preparation-note match.
                target = match.possible if normalize(line) in names else match.uncertain
                target.append(line)
        for row in recipe.content.structured_ingredients:
            ambiguous = row.name and re.search(r"\b(?:or|and)\b|/", row.name)
            if not row.name or ambiguous:
                match.uncertain.append(row.original_text)
            elif assume_basics and category_for(row.name) in {"salt", "spices", "oils", "water"}:
                match.assumed.append(row.original_text)
            elif normalize(row.name) in names:
                (match.possible if row.needs_review else match.available).append(row.original_text)
            elif row.needs_review:
                match.uncertain.append(row.original_text)
            else:
                match.missing.append(row.original_text)
        match.beyond_limit = len(match.missing) + len(match.uncertain) > max_missing
        if match.available or match.possible:
            results.append(match)
    results.sort(key=lambda item: (
        item.beyond_limit,
        -(len(item.available) + len(item.possible)),
        -(len(item.available) + len(item.possible)) / max(1, len(item.recipe.content.ingredients) - len(item.assumed)),
        len(item.missing) + len(item.uncertain), -len(item.available),
        item.recipe.title.casefold(), str(item.recipe.id),
    ))
    return results[:5]


def compare():
    dataset, collection = cases(), catalog()
    keys = {str(recipe.id): key for key, recipe in collection.items()}
    frozen = {"cases": [case.model_dump() for case in dataset],
              "recipes": {key: recipe.model_dump(mode="json") for key, recipe in collection.items()}}
    matchers = {
        "exact": lambda recipes, pantry, basics, limit: exact_matches(recipes, pantry, basics, limit),
        "aliases_only": lambda recipes, pantry, basics, limit: exact_matches(recipes, pantry, basics, limit, aliases=True),
        "current": find_matches,
    }
    report = {
        "experiment_version": "retrieval-comparison-v1", "dataset_version": DATASET_VERSION,
        "created_at": datetime.now(ZoneInfo("America/Los_Angeles")).isoformat(),
        "dataset_sha256": hashlib.sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest(),
        "production_matching_sha256": hashlib.sha256((Path(__file__).parents[2] / "recipe_finder" / "matching.py").read_bytes()).hexdigest(),
        "comparison_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "dataset_snapshot": frozen, "methods": {},
        "limitations": ["Development set used during implementation, not held out.",
                        "Known pantry inputs bypass model interpretation, including negation.",
                        "Eight sample recipes and ten cases; no latency, OCR, dietary or quantity-sufficiency evaluation.",
                        "Top-five membership is assessed; ordering within relevant results is not separately scored.",
                        "Literal baselines require full original-line equality for unstructured recipes; current matching additionally parses ingredient heads."],
    }
    for name, matcher in matchers.items():
        entries = []
        for case in dataset:
            actual = [snapshot(match, keys) for match in matcher(list(collection.values()), case.pantry, case.assume_basics, case.max_missing)]
            entries.append({"case_id": case.id, "expected": case.expected,
                            "actual": actual, "scores": score(case, actual)})
        expected_count = sum(len(entry["expected"]) for entry in entries)
        returned_count = sum(len(entry["actual"]) for entry in entries)
        missed_count = sum(len(entry["scores"]["missing_expected"]) for entry in entries)
        unexpected_count = sum(len(entry["scores"]["unexpected"]) for entry in entries)
        found = expected_count - missed_count
        recalls = [entry["scores"]["recall_at_5"] for entry in entries if entry["scores"]["recall_at_5"] is not None]
        report["methods"][name] = {
            "summary": {"cases": len(entries),
                        "full_check_passes": sum(entry["scores"]["passed"] for entry in entries),
                        "exact_recipe_set_passes": sum(entry["scores"]["checks"]["expected_recipe_set"] for entry in entries),
                        "expected_recipe_occurrences": expected_count, "returned_recipe_occurrences": returned_count,
                        "found_expected": found, "missed_expected": missed_count,
                        "unexpected_recipes": unexpected_count,
                        "micro_recall_at_5": found / expected_count if expected_count else None,
                        "micro_precision_at_5": found / returned_count if returned_count else None,
                        "mean_recall_at_5": sum(recalls) / len(recalls) if recalls else None},
            "results": entries,
        }
    return report


def save(report, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("evals/finder/results/retrieval_comparison_v1.json"))
    args = parser.parse_args()
    report = compare()
    save(report, args.output)
    print(json.dumps({name: value["summary"] for name, value in report["methods"].items()}, indent=2))
    print("Saved:", args.output)
