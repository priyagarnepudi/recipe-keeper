"""Judge agreement with current human labels; bad is the positive class."""


def compare(runs, attempts):
    pairs, pending, errors, unlabelled = [], 0, 0, 0
    for run in runs:
        if run["label"] is None:
            unlabelled += 1
            continue
        attempt = attempts.get(run["id"])
        if attempt is None:
            pending += 1
        elif attempt["error"] or not attempt["verdict"]:
            errors += 1
        else:
            pairs.append({"run_id": run["id"], "recipe": run["recipe_title"], "human": run["label"], "judge": attempt["verdict"]["label"], "reasoning": attempt["verdict"]["reasoning"]})
    tp = sum(p["human"] == "bad" and p["judge"] == "bad" for p in pairs)
    tn = sum(p["human"] == "good" and p["judge"] == "good" for p in pairs)
    fp = sum(p["human"] == "good" and p["judge"] == "bad" for p in pairs)
    fn = sum(p["human"] == "bad" and p["judge"] == "good" for p in pairs)
    return {
        "compared": len(pairs), "pending": pending, "errors": errors, "unlabelled": unlabelled,
        "accuracy": (tp + tn) / len(pairs) if pairs else None,
        "bad_precision": tp / (tp + fp) if tp + fp else None,
        "bad_recall": tp / (tp + fn) if tp + fn else None,
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "pairs": pairs, "disagreements": [p for p in pairs if p["human"] != p["judge"]],
    }
