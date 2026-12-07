# Manual extraction evaluations

## Retrieval comparison

Run `uv run --locked python -m evals.finder.compare`. This is a free, deterministic
experiment on `finder-dev-v1`, not an LLM evaluation. It does not read or write the
live recipe library or alter production matching. The output defaults to
`evals/finder/results/retrieval_comparison_v1.json`; use `--output PATH` to retain a
separate rerun. The committed report contains only hand-authored sample data.

Three approaches are compared:

1. **Exact:** case/whitespace normalization, then full structured-name equality or
   full original-line equality for unstructured recipes.
2. **Aliases only:** the same matching with the production explicit alias map.
3. **Current:** production aliases plus conservative ingredient-head partial
   matching, with source/form restrictions and possible-match review labels.

Candidate eligibility, ambiguity/review handling, pantry assumptions, preferred
missing-limit fallback, ranking and five-result cutoff are held constant. Raw-line
parsing/preparation handling is intentionally absent from the exact baselines and
part of the current matching approach. The report freezes all cases/recipes and
records dataset and implementation hashes, expected/returned recipes, classification
checks, misses, unexpected results, macro recall and micro recall/precision.

Micro recall = total expected occurrences retrieved / total expected occurrences.
Micro precision = total expected occurrences retrieved / total returned occurrences.
An occurrence is one recipe in one request. Macro recall averages only the eight
cases with nonempty expected sets; empty-set cases still contribute to exact-set
and full-check pass counts. A full-check pass requires the exact expected recipe
set and every ingredient-category assertion specified for that case. Relevant
result ordering is not separately scored.

Observed results: exact found 9/13 expected occurrences (7/10 full passes), aliases
found 11/13 (8/10), and current found 13/13 (10/10). No approach returned unexpected
recipes; all had 100% micro precision. Exact missed eggs/pasta in reported-pantry,
salad in plural-alias, and pasta in above-limit. Aliases recovered eggs and salad;
partial matching recovered pasta from prepared ingredient names. The current
approach is retained on this evidence, not claimed universally optimal.

These are ten development cases with eight sample recipes, already used during
implementation. There is no independent held-out set, statistical significance
claim, retrieval latency benchmark or real-world semantic accuracy estimate.
Known pantry lists bypass the model, including for the case named negation;
separate live-agent evals assess that interpretation. See
`tests/test_retrieval_comparison.py` for reproducibility and metric checks.

## Meal-planning evaluations

Choose **Evaluations → Meal planning**. Inspect one of three fixed development
requests and explicitly run **Run planning eval (paid)**. These use hand-authored
demo recipes rather than your private library; no meal plan is saved. Production
validation checks recipe IDs, week boundaries, occupied/duplicate slots and exact
preview agreement. Reference checks additionally assess requested count, dinner
slots, distinct recipes, existing assignment preservation and use of all four tools.
Results and frozen inputs are retained in `data/evaluations/planning/*.json`.
Execution errors have no pass/fail quality score. A FunctionModel test exercises
the real tool loop offline; this does not prove real model quality.
`evals/planning.py` contains cases, runner and viewer. Broaden the set with unseen
requests before interpreting pass rates as general reliability.

## Recipe finder evaluations

In **Evaluations**, choose **Recipe finder**, inspect the fixed cases, then click
**Run free matching evals**. This development suite uses hand-authored sample
recipes independent of the live library. It exercises the production matcher with
known pantry lists. No AI calls or recipe/meal-plan writes occur. An optional
explicit **Run selected agent eval (paid)** runs one fixed request through the
production Pydantic AI tool workflow, including interpretation, retries and matching.
It adds a pantry-interpretation check and records successful-run tool calls, model,
duration and token usage. Failed execution is an error, not a quality verdict;
raw provider messages are not persisted and failed-call tokens may be unknown.

Each run preserves its dataset snapshot/hash/version, matching-source hash, agent
instructions (agent mode), expected and actual recipe IDs/categories, and scores
under `data/evaluations/finder/<run-id>.json`. Repeated runs append history. Reports
can be inspected or downloaded in the UI; refresh never reruns a model. Run the
free suite from the CLI with `uv run python -m evals.finder.run`.

Recall@5 measures the proportion of expected recipes retrieved; precision@5 measures
the proportion of returned recipes expected. Cases require exact expected recipe
sets and their specified ingredient-category checks; agent cases additionally need
the expected pantry interpretation (canonical aliases allowed). Empty expected
sets have no recall denominator and are excluded from mean recall. Errors are
counted separately; passing counts always show the full attempted case count.
These cases cover known development examples, not held-out general accuracy. Free
matching success does not demonstrate that the real model understands negation or
typos: run and inspect the separate agent evaluations for that.

Files: `finder/dataset.py` (fixed data), `finder/run.py` (runner, scoring, history),
`finder/app.py` (viewer), `tests/test_finder_evals.py` (offline verification).
This follows the course input/run/output/tool/score/review workflow; deterministic
reference checks replace an LLM judge where explicit answers are available.

This is the first stage of the course-aligned evaluation workflow: capture original model outputs and obtain human labels. It now also supports an independent screenshot-grounded LLM judge and agreement metrics against your human labels.

## Use the screen

Run the normal app (`uv run streamlit run app.py`) and choose **Evaluations** in the sidebar.

1. Select a saved recipe, then click **Run extraction for evaluation**. This makes a fresh, paid extraction request on the original screenshots. Previously corrected recipe content is never passed to the extractor.
2. Compare the screenshot snapshots with the read-only original AI output.
3. Choose **Good**, **Bad**, or **Not labelled**. A Bad label requires a nonblank comment. Leave the run unlabelled if the source cannot be read reliably.
4. Click **Save label** or **Save label & next**. The latter finds the next unlabelled run, wrapping to the beginning if necessary.

Labelling, changing runs, and refreshing do not trigger extraction calls. Repeated explicit extraction requests create distinct runs, each with its own cost. Failed requests show an error and do not create a partial evaluation record; retrying can incur another charge.

## Rubric: extraction-v1

- Good: preserves all readable ingredients, quantities, units, and essential cooking steps. Flags missing or unreadable information instead of inventing it.
- Bad: omits or changes an ingredient, quantity, unit, or essential instruction, or invents missing cooking information.
- Equivalent wording is fine. Cuisine and tag preferences do not determine the initial label.

## Files and data

- `manual/app.py`: Streamlit labeling UI and rubric.
- `manual/run.py`: production extractor orchestration for an evaluation run.
- `manual/storage.py`: validation and separate evaluation database.

The database is `data/evaluations/manual.sqlite3` (or under `RECIPE_DATA_DIR` when configured). Its `runs` table contains the source recipe ID/title, timestamp, configured model, extraction instructions, rubric version, duration, and original structured AI output. Its `screenshots` table stores independent image copies as SQLite BLOBs in reading order. The output and all image copies are saved together in one database transaction.

Label operations update only the label, comment, and labeling timestamp. Editing the recipe library later does not change an evaluation's output or screenshots. Back up the full `data/` directory; evaluation records include private recipe content and remain excluded from Git.

## Verification and limitations

`uv run pytest` tests image ordering, independent snapshots, output preservation, label validation and persistence, failure handling, selection/navigation, and no repeated extraction on label actions. Provider requests are disabled and test extractors are injected. No paid calls are made by these checks.

The manual progress count reports labeling completeness, not accuracy. Model tokens and cost are not recorded yet. Library edits and old corrected outputs cannot reconstruct an original extraction; run a fresh evaluation instead. Next: run the implemented judge explicitly on your labelled cases, inspect disagreements, and develop new held-out examples.


## LLM judge: recipe-judge-v2

After labeling, click **Judge unjudged labelled runs** in Evaluations. It runs only on labelled evaluations without a successful latest verdict for the configured judge model/version, including failed attempts for retry. No recipe extraction is repeated. Each judge call sends the preserved screenshots and original output to OpenAI; API charges apply. Refreshing and changing labels never run the judge.

`RECIPE_JUDGE_MODEL` defaults to `openai:gpt-4o-mini`. Set it in `.env` to a vision-capable model you can access. Restart the app after changing environment configuration.

The prompt receives only original extraction JSON and screenshot bytes, not the human label, comment, or corrected library content. The judge checks ingredients, quantities, instructions, invented information, and failure to flag observable gaps. It must not assume an entirely unseen section exists. Missing information appropriately warned about is not itself a failure. Pydantic validates Good/Bad, a concise explanation, and specific issues. Request limits, timeouts, content-excluding instrumentation, and output limits follow the extraction setup.

The `judge_attempts` table is append-only. It stores the evaluation ID, model, judge prompt/version, verdict or error type, timestamp, elapsed time, and input/output token usage. Human labels and original outputs are untouched. Failed calls have no quality verdict; they are displayed separately and excluded from agreement metrics. Cost in dollars is not estimated. Rejudging from an individual run preserves history; the comparison uses only the latest attempt per run for the current model/version. Increment JUDGE_VERSION whenever the rubric/prompt changes.

Metrics use Bad as the positive class:

- Accuracy = all agreements / compared runs.
- Bad-case precision = human Bad + judge Bad / all judge Bad.
- Bad-case recall = human Bad + judge Bad / all human Bad.
- A zero denominator displays N/A. Unlabelled, pending, and failed cases are excluded and counted separately.

The confusion matrix and disagreement list help inspect false alarms and missed failures. Scores reflect agreement with CURRENT human labels, so correcting a label updates the report without another model call. The initial small set is for developing the judge, not an independent held-out accuracy benchmark. Inspect disagreements and add new cases before treating results as evidence of general reliability.

### Judge implementation

- `manual/judge.py`: independent multimodal Pydantic AI judge and bounded execution.
- `manual/judge_storage.py`: append-only verdict/error history.
- `manual/metrics.py`: deterministic confusion matrix and agreement metrics.
- `manual/judge_app.py`: batch judging, per-run judging/history, and comparison UI.
- `tests/test_judge.py`: offline TestModel coverage of blind prompts, preserved human records, failures, metrics, and explicit-call-only behavior.


### v2 evidence protocol

Every issue has a category (`extraction_error` or `source_ambiguity_unflagged`), one or more source quotes with 1-based screenshot numbers, a cited extraction field, an exact extraction quote OR a description of absent content, and an explanation linking the evidence to the problem. Bad requires at least one issue; Good has none.

The judge must distinguish transcription errors from faithfully copied source inconsistencies. For example, stevia or flax egg present in both source instructions and extracted instructions cannot be called invented or missing. An unresolved mismatch with the source ingredient list is instead a source ambiguity, requiring evidence of the conflicting source lines and the absence of a suitable warning.

After the model returns, extraction quotes are checked against the cited output field (allowing whitespace normalization); screenshot numbers must refer to an existing snapshot. Failed checks are saved as `EvidenceValidationError`, not as Bad quality verdicts. These validation errors are excluded from agreement scores. Source-quote accuracy and absence claims are not automatically verified by these checks: inspect the evidence manually.

All v1 attempts remain in history. The current comparison selects only v2 attempts for the configured model, so v1 and v2 scores are not mixed. First select the cookie evaluation and use **Judge / rejudge this run** to make ONE paid call for review. Do not run the whole batch until that explanation has been inspected. No automatic paid migration or rejudging takes place.

### Safe failure diagnostics

New failed judge attempts include `diagnostics`: a fixed summary, allowlisted exception-chain names, and allowlisted validation field paths/rules. Pydantic AI retry feedback and chained validation exceptions are inspected in memory; raw response bodies, validation inputs, arbitrary error messages, provider details, and secrets are not persisted. Application-authored consistency-rule text may be retained exactly. A diagnostic field path can identify missing evidence fields or a verdict/issue inconsistency.

An additive nullable column preserves all old attempts; old failures display a notice that their detailed cause cannot be recovered. Diagnostics do not change the judge model, rubric version, or retry budget. Failed attempts remain excluded from agreement metrics. One new explicit paid attempt may be needed to diagnose a prior failure. Test coverage includes a real TestModel validation-retry failure and legacy database migration, with provider requests disabled.

Evidence-check failures now include the 1-based issue number and the cited extraction field, or the invalid screenshot number and available screenshot count. These details are application-generated; raw quotations and model responses remain excluded from failure diagnostics. Earlier attempts retain their original diagnostics and cannot be retroactively expanded. When a completed model response fails the subsequent evidence check, its known token usage is now retained. Matching rules, model, prompt version, and retry limits are unchanged.
