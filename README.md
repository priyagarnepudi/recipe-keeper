# Recipe Keeper

Recipe screenshots are easy to collect and difficult to use when deciding what to
cook or buy. Recipe Keeper turns grouped screenshots into a reviewed recipe library,
finds dishes from pantry ingredients, proposes weekly meals and prepares a shopping
list that distinguishes purchases from ingredients already on hand.

**Project evidence** · [Quick start](#quick-start) · [Testing](#testing) ·
[Evaluation results](#evaluations) · [Monitoring](#monitoring) · [Self-evaluation](#self-evaluation)

## Demo

This screenshot replays a recorded live-model evaluation in the Streamlit meal
planner using the four sample recipes. The request was “Suggest three different
dinners on empty days. Use saved recipes and preview groceries.” The agent proposed
cottage cheese pasta, tomato pasta and chickpea spinach skillet. The grocery preview
listed cooked chickpeas, spinach and olive oil to buy.

![Streamlit replay showing the request, the agent's reply and three proposed dinners](docs/images/meal-planning-demo.png)

The run passed all five planning checks. The app's local monitoring panel recorded
10.843 seconds, 6,793 input tokens, 475 output tokens and six calls across four tools.
View the [local monitoring screenshot](docs/images/planning-activity.png) and
[recorded evaluation results](docs/EVALUATION_RESULTS.md) without an API key.

## Features

- Group and reorder up to 12 screenshots per recipe; retain the originals.
- Extract cooking content with Pydantic AI, then review it before saving.
- Structure ingredient names, exact fractions, units and uncertainty flags.
- Find up to five saved recipes, including clearly labelled partial matches.
- Plan a Monday–Sunday week manually or request an AI proposal for empty slots.
- Preview groceries using exact Python calculations and explicit unit conversions.
- Separate pantry matches, exclusions, manual purchases and unresolved needs.
- Run extraction, retrieval and planning evaluations with preserved results.
- Inspect model/tool activity through Logfire and local planning telemetry.

The app runs locally with Streamlit. Deployment and sign-in are not included.

## Quick start

Prerequisites: uv and Python 3.13 or newer. Run commands from the repository root.
`uv.lock` pins the resolved dependencies; the first sync needs network access
unless the packages are cached. Install uv using its official installation guide.

```sh
uv sync --locked
cp .env.example .env
uv run --locked streamlit run app.py
```

Open <http://127.0.0.1:8502/>. The port is configured in `.streamlit/config.toml`.
Stop Streamlit with Ctrl+C. Screenshot storage, manual planning, groceries, free
matching evals and offline tests work without an API key.

Configure `.env` locally:

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | Required for real agent and judge calls |
| `RECIPE_MODEL` | Application agents; default `openai:gpt-4o-mini` |
| `RECIPE_JUDGE_MODEL` | Independent extraction judge; default `openai:gpt-4o-mini` |
| `LOGFIRE_TOKEN` | Optional write token for remote telemetry |

Keep `.env` private. Restart after configuration changes. Extraction and judging
require an image-capable model accessible to your account. Explicit AI actions
incur API charges; retries may add requests. Reviewing saved results or refreshing
does not trigger a model call.

## Reproduce a demo without private recipes

The demo includes four hand-authored recipes and labelled demo image cards. They
are sample data, not outputs from screenshot extraction. Its directory is separate
from the normal collection. Repeated seeding does not duplicate recipes.

```sh
uv run --locked python -m demo --data-dir data/demo
RECIPE_DATA_DIR=data/demo uv run --locked streamlit run app.py
```

If port 8502 is occupied, stop that instance or add `--server.port 8503` to the
second command. On PowerShell, set `$env:RECIPE_DATA_DIR="data/demo"` before
running Streamlit. Set the data directory in the process environment before startup;
storage modules initialize the path when imported.

1. Open Meal planner and select a week.
2. Under Weekly grocery list, save `eggs, tomatoes, onions, pasta, cottage cheese`
   as pantry names for that week.
3. Expand Suggest meals with AI and request three different dinners in empty slots.
4. Inspect the proposal, source warnings and whole-week grocery preview.
5. Click Save proposed meals to commit, or Discard proposal to keep the week unchanged.
6. Check To buy and Already have—check quantity; move items to To buy if needed.

AI steps require your own key. The manual planner and groceries work without it.
Demo seeding refuses an occupied, unmarked directory and the normal `data/` root.

## Agents and orchestration

Streamlit executes UI and Python services in one process. Five specialized
Pydantic AI agents handle interpretation; Python owns persistence and arithmetic.

| Agent | Source | Responsibility |
| --- | --- | --- |
| Extraction | `extraction.py` | Ordered screenshots to validated recipe content |
| Ingredient structuring | `ingredient_structuring.py` | Original lines to proposed structured rows |
| Recipe finder | `recipe_finder/agent.py` | Interpret pantry text and call a search tool |
| Meal planning | `meal_planner/agent.py` | Use four tools to propose checked additions |
| Extraction judge | `evals/manual/judge.py` | Assess original extraction against screenshots |

Agents do not call one another directly. Extraction reuses structuring instructions
as prompt text; this is not another agent invocation. UI actions and eval runners
coordinate calls. Shared recipe data and Python services connect the workflows.

### Four read-only planning tools

| Tool | Purpose |
| --- | --- |
| `get_week_plan` | Inspect the selected saved week and pantry |
| `search_recipes` | Retrieve saved candidates, optionally filtering title/cuisine/tag text |
| `get_recipe_details` | Inspect retrieved ingredients, instructions and warnings |
| `preview_grocery_list` | Validate additions and calculate combined-week groceries |

The model requests tools; Pydantic AI dispatches the Python implementations in
`meal_planner/tools.py` and sends results back. The agent must inspect every chosen
recipe and preview the exact proposal. Validation rejects unpreviewed additions,
unknown IDs, occupied/duplicate slots and dates outside the selected week. Search
uses saved pantry names. Update pantry stock in the editor before requesting meals.

Nothing is saved during generation. Save proposed meals rechecks the saved week,
recipes and preferences against their original fingerprint, then merges additions.
Changed inputs require a new proposal. Existing assignments are preserved. Unsaved
manual selections are not inputs to an AI proposal.

Planning is bounded to 12 model requests and 30 tool calls, with one configured
validation retry, a 60-second per-request timeout and a 3,500-token output limit.
These are ceilings, not guaranteed latency or cost. The finder has one registered
`search_recipes` tool and a smaller request/tool budget.

### Context and trust boundaries

Instructions define each agent's task. Screenshots, requests and recipes are
untrusted data. Local dependency objects hold recipes, plan and preferences;
they are not automatically sent wholesale to the model. Tool results expose
relevant saved information. Schemas and business checks do not prove semantics.

Drafts, finder results and proposals use Streamlit session state, not durable chat
memory. Finder output displays Python-computed matches rather than final model
prose. No embeddings, vector index or background folder watcher is implemented.

## Recipes, pantry and groceries

Upload all screenshots for one recipe together and reorder them before saving.
PNG/JPEG/WebP are supported, at most 12 images and 8 MB per image. Review extracted
steps and ingredients. Missing/conflicting content belongs in warnings. A separate
cropped dish photo is not created.

Structure ingredients parses saved lines without changing original wording.
Structured rows must preserve source lines in order. Amounts accept decimal,
mixed and Unicode fractions and are stored as exact rational text. Unknown amounts
remain null and flagged for review. AI proposals require explicit review/save.

Groceries use the last saved weekly plan. Each recipe appearance contributes one
full original quantity set. No serving scaling, consumption tracking or leftovers
are calculated. Conversions are explicit: US tablespoons/teaspoons, metric
mass/volume and weight pounds/ounces. Cups do not convert to grams; forms stay distinct.

Save pantry names per week or explicitly copy the finder's understood ingredients
to a week. Conservative name/alias matches move to Already have—check quantity.
This does not subtract stock amounts. Unclear alternatives remain for review.
Replacing a pantry resets its purchase overrides.

Salt/spice/oil/cooking-water exclusions support individual restores. Manual additions
always remain purchases. CSV rows distinguish purchases, pantry requirements,
unresolved lines and warnings. Review source warnings before shopping.

## Testing

```sh
uv run --locked pytest -q
```

Tests cover schemas/storage, exact arithmetic, source preservation, UI save/discard,
pantry matching, stale proposals, tool dispatch, retries and eval scoring. TestModel,
FunctionModel and injected functions prohibit real provider requests. Temporary
storage isolates fixtures from your recipe collection.

The planning integration test executes all four real tools with a simulated model.
It checks generation without saving, exact preview agreement and explicit acceptance.
The locked dependencies were also installed in a separate temporary environment;
tests and demo seeding can run without private recipes or paid model calls.

## Evaluations

Choose Evaluations in the sidebar. Execution errors remain separate from quality
failures; a failed judge call is never silently treated as a Bad recipe.

| Evaluation | Reference and checks | Storage |
| --- | --- | --- |
| Extraction | Screenshots/output, human Good/Bad labels/comments, judge evidence and agreement | `data/evaluations/manual.sqlite3` |
| Finder matching | Fixed pantry, expected recipe set and ingredient checks | `data/evaluations/finder/*.json` |
| Finder agent | Real request interpretation plus matching checks | Same finder reports |
| Meal planning | Fixed demo cases, counts, dinner slots, distinct recipes, preservation and four tools | `data/evaluations/planning/*.json` |

Run the free matching baseline:

```sh
uv run --locked python -m evals.finder.run
```

Compare retrieval approaches on the same fixed inputs without model calls:

```sh
uv run --locked python -m evals.finder.compare
```

| Retrieval approach | Cases passing all checks | Expected recipes found | Unexpected recipes |
| --- | --- | --- | --- |
| Exact full-name/line matching | 7/10 | 9/13 (69.2%) | 0 |
| Exact matching with explicit aliases | 8/10 | 11/13 (84.6%) | 0 |
| Current aliases plus conservative partial matching | 10/10 | 13/13 (100%) | 0 |

Counts aggregate recipe occurrences across requests, not distinct library recipes.
All methods use the same eight sample recipes, ten cases, pantry inputs, ranking
and top-five cutoff. The current method is retained because it recovered more
expected candidates without additional unexpected results on this development set.
All methods had 100% micro precision here; the observed improvement is recall,
not demonstrated precision superiority. Ground-truth pantry lists bypass language
interpretation, so this comparison does not test model negation handling.
See [methodology](evals/README.md#retrieval-comparison) and the committed
[full comparison report](evals/finder/results/retrieval_comparison_v1.json).

Paid finder/planning cases run through explicitly labelled buttons. Reports retain
inputs, outputs, checks and available metadata. See [evaluation procedures](evals/README.md).
See [recorded verification evidence](docs/EVALUATION_RESULTS.md) for the current
test results and the distinction between simulated and real-model runs.

Recorded development results:

| Run | Result |
| --- | --- |
| Matching baseline | 10/10 passed |
| Live agent, reported-pantry | 1/1 passed |
| Live agent, negation | 1/1 passed |
| Live planner, one-dinner | 1/1 passed |
| Live planner, preserve-existing | 1/1 passed |
| Live planner, three-distinct-dinners | 1/1 passed |

These are development examples, not held-out accuracy. Three fixed planning
requests passed with the real model; broader reliability remains unmeasured.
Simulated tool tests are recorded separately from real-model checks.
The extraction judge has known evidence-validation failures. Invalid attempts are
retained as errors and excluded from agreement scores.

## Monitoring

All agents use content-excluding Logfire instrumentation. Planning also records
model, status, latency, tool names/durations and known token usage in
`data/monitoring/`. View Recent planning activity inside the AI planning panel.
Local operational records exclude prompts, recipe content, credentials and raw
provider messages. Failed calls can have unknown usage; dollar cost is not estimated.

With `LOGFIRE_TOKEN` configured, send a demo-only trace without an OpenAI call:

```sh
uv run --locked python -m monitoring --smoke-check
```

Confirm `recipe keeper monitoring smoke` and its four tool spans in your Logfire
project. This uses a simulated model and is not a quality benchmark. See
[monitoring setup and troubleshooting](docs/MONITORING.md) for privacy and verification.

## Code organization and data

| Path | Responsibility |
| --- | --- |
| `app.py` | Streamlit entry point and routing |
| `models.py`, `storage.py` | Recipe contracts, SQLite and screenshots |
| `extraction.py`, `ingredient_structuring.py`, `ingredient_review.py` | Ingestion agents and review |
| `recipe_finder/` | Finder agent, deterministic retrieval and UI |
| `meal_planner/agent.py`, `tools.py`, `proposal.py`, `assistant.py` | Planning, four tools, validation and confirmation |
| `meal_planner/models.py`, `storage.py`, `app.py` | Weekly contracts, persistence and manual planner |
| `groceries/` | Arithmetic, pantry partitioning, preferences, UI and CSV |
| `evals/` | Extraction/finder/planning evaluation workflows |
| `monitoring.py` | Safe local records and remote smoke check |
| `demo.py` | Separate hand-authored demo collection |
| `tests/` | Offline unit, integration and Streamlit checks |

Default data is under `data/`: recipe DB/images, plan DB, grocery preferences,
evals and telemetry. Back up the full directory. Set `RECIPE_DATA_DIR` in the process
environment before startup for another location. Secrets/data/environments are Git-ignored.

## Limitations

Extraction and pantry interpretation can be wrong; review sources. Presence-only
stock is not quantity accounting. Tags/cuisine are not allergy, dietary or nutrition
guarantees. Suggestions use saved recipes, not web search. Voice, durable chat,
scaling, stock consumption, leftovers, deployment and sign-in remain future work.
The older Word architecture document is a December 2 snapshot; this README describes
the current planning workflow.

## Self-evaluation

- **Application and testing.** The reviewed recipe library, meal planner and grocery
  preview work together. All 139 offline tests passed, including coverage for
  exact grocery calculations, stale proposals and explicit confirmation before saving.
- **Agent quality.** Matching passed 10/10 fixed cases, and all three live planning
  cases passed. These development cases leave reliability on new recipes and
  ambiguous requests unmeasured. The independent extraction judge supports human
  comparison, but some verdicts fail quote validation and are excluded from agreement.
  The next evaluation priority is to fix that failure and rerun the judge on a fresh
  labeled extraction set. [Extraction judge workflow](evals/README.md#llm-judge-recipe-judge-v2)
- **Monitoring.** Local records made planning status, latency, tool activity and
  usage inspectable. The Logfire smoke check completed an SDK flush. Remote dashboard
  visibility still needs verification in a signed-in Logfire session.
  [Monitoring verification](docs/MONITORING.md)
