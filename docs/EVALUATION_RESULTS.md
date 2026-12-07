# Evaluation evidence

Snapshot: December 4, 2026. Results below distinguish deterministic regression
checks, simulated model integration, real model evaluations and telemetry checks.

| Check | Observed result | Interpretation |
| --- | --- | --- |
| Full pytest suite | 139 passed | Offline application, tool, UI, storage, scoring and retrieval-comparison checks |
| Separate locked environment | 112 packages installed from the existing cache; 139 tests passed | Dependency/environment verification without private recipes |
| Demo seeding | Four recipes created in a separate temporary directory; repeat seeding checked | Reproducible sample data independent of the live collection |
| Finder matching baseline | 10/10 passed, run `5ab2e1dd` | Fixed development inputs and expected retrieval/classifications |
| Retrieval comparison | Exact 9/13 expected occurrences; aliases 11/13; current 13/13; zero unexpected results for all | Same fixed data, ranking and cutoff; development-set recall improvement |
| Live finder, reported-pantry | 1/1 passed, run `02dbe12c` | Real model interpreted the pantry example and retrieved expected fixtures |
| Live finder, negation | 1/1 passed, run `f101a070` | Real model omitted unavailable ingredients in this example |
| Planning tool integration | Four real tools exercised with FunctionModel | Model/tool loop, exact preview, preservation and confirmation are regression tested |
| Live planning, one-dinner | PASS, run `bd2ce296`, 11.279 seconds | One dinner returned; all five reference checks passed |
| Live planning, preserve-existing | PASS, run `f7866bf9`, 9.688 seconds | Existing assignment preserved; all five reference checks passed |
| Live planning, three-distinct-dinners | PASS, run `11238e57`, 10.843 seconds | Three different dinner recipes; each inspected before grocery preview; all checks passed |
| Logfire smoke check | Four tools completed; SDK flush completed without export errors in the network-enabled check | Simulated-model trace export, with demo inputs only; no OpenAI call |
| Remote trace inspection | Browser sign-in required | Dashboard visibility was not independently confirmed |

The fixed cases are development examples, not an independent held-out accuracy
benchmark. A 100% result on one case does not describe overall model reliability.
The three planning reports identify model `gpt-4o-mini-2024-07-18`. They verify
requested count, dinner slots, distinct recipes, existing assignment preservation
and all four tools. Production validation additionally enforces valid IDs, week
boundaries, empty slots and exact preview agreement. The saved UTC timestamps fall
on December 5; these runs occurred on December 4 in America/Los_Angeles.
Expand coverage with new requests, ambiguous stock, sparse libraries, full weeks,
conflicting preferences and source warnings. Preserve failure cases as well as passes.

## Retrieval comparison

The committed [comparison report](../evals/finder/results/retrieval_comparison_v1.json)
preserves the fixed dataset and method outputs. The existing production method was
retained: aliases recovered known spelling/name variants and partial matching
recovered prepared ingredient names. Exact matching passed 7/10 cases, aliases-only
8/10, and current matching 10/10. Micro recall was 69.2%, 84.6% and 100%, respectively.
All three had 100% micro precision on this small set, so no precision advantage is
claimed. This experiment measures retrieval with known pantry names, not language
interpretation. See [evaluation methodology](../evals/README.md#retrieval-comparison)
for controls, metric definitions and limitations.

## Known judge failure

The extraction judge sometimes returns an extraction quotation that fails the
field-level evidence check. Such attempts retain safe diagnostics and known usage
but have no quality verdict. They are excluded from human/judge agreement metrics.
The validation issue remains open; deterministic finder/planning checks do not
depend on this judge.

## Repeat the checks

```sh
uv sync --locked
uv run --locked pytest -q
uv run --locked python -m demo --data-dir data/demo
uv run --locked python -m evals.finder.run
uv run --locked python -m evals.finder.compare
```

Use **Evaluations → Meal planning** to inspect the retained live runs. Running a
case again through **Run planning eval (paid)** creates another paid attempt.
Inspect the proposal, checks and tool activity.
This uses sample recipes and never commits a weekly plan. A retry is another paid
attempt; failures are retained as execution errors, not silently labelled Bad.

For monitoring, follow [MONITORING.md](MONITORING.md). The smoke check uses a
simulated model; it must not be reported as a real-model performance evaluation.
