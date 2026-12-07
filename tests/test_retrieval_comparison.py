import json

from pydantic_ai import models as ai_models

import storage
from evals.finder.compare import compare, save
from evals.finder.dataset import catalog
from recipe_finder.matching import find_matches


def test_comparison_is_offline_fixed_and_uses_production_outputs(monkeypatch):
    monkeypatch.setattr(ai_models, "ALLOW_MODEL_REQUESTS", False)
    monkeypatch.setattr(storage, "list_recipes", lambda: (_ for _ in ()).throw(AssertionError("No live library")))
    report = compare()
    again = compare()
    assert report["dataset_sha256"] == again["dataset_sha256"]
    assert report["methods"] == again["methods"]
    assert set(report["methods"]) == {"exact", "aliases_only", "current"}
    collection = catalog()
    for case, entry in zip(report["dataset_snapshot"]["cases"], report["methods"]["current"]["results"]):
        actual = find_matches(list(collection.values()), case["pantry"], case["assume_basics"], case["max_missing"])
        assert [str(match.recipe.id) for match in actual] == [item["recipe_id"] for item in entry["actual"]]


def test_metrics_include_misses_false_matches_and_consistent_denominators(tmp_path):
    report = compare()
    for method in report["methods"].values():
        summary = method["summary"]
        assert summary["found_expected"] + summary["missed_expected"] == summary["expected_recipe_occurrences"]
        assert summary["found_expected"] + summary["unexpected_recipes"] == summary["returned_recipe_occurrences"]
        assert summary["cases"] == 10
    exact, aliases, current = [report["methods"][name]["summary"] for name in ["exact", "aliases_only", "current"]]
    assert exact["found_expected"] < aliases["found_expected"] < current["found_expected"]
    assert current["unexpected_recipes"] == 0
    assert current["full_check_passes"] == 10
    target = tmp_path / "comparison.json"
    save(report, target)
    assert json.loads(target.read_text()) == report
