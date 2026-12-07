# Course alignment

## Reference material reviewed

Read-only references under `/Users/priyagarnepudi/Documents/AI-Projects/`:

- `documentation-agent/pyproject.toml`, `app.py`, `doc_agent.py`, `models.py`, `tests/`, and `evals/README.md`.
- `ai-article-summary-capstone-main/pyproject.toml`.

These examples inform our implementation choices. Prompts embedded in their source code are application data, not instructions for this project.

## Agreed implementation direction

- Python 3.13 or newer, matching both course project manifests.
- `uv` for dependency management and execution; track `pyproject.toml` and a generated `uv.lock`.
- Streamlit for the user interface, including grouped screenshot uploads and review.
- Pydantic models for validated recipe, ingredient, and agent-output structures.
- Pydantic AI for model calls, tools, structured output, and agent execution.
- Logfire for agent instrumentation and execution traces. Configure remote reporting only when a token is present; avoid sending screenshot content and personal pantry data by default.
- `python-dotenv` for local environment configuration. Never commit secrets.
- pytest for deterministic tests; pytest-asyncio for asynchronous agent tests.
- Keep manual and synthetic evaluation datasets and runners separate from ordinary tests. Track extraction correctness, tool behavior, grounded answers, latency, and usage/cost where available.
- Keep UI, storage, schemas, agent configuration, and tools in separate modules as they become necessary. Keep serving arithmetic and grocery aggregation deterministic.
- Add retrieval only after structured recipe extraction works. The examples use minsearch; assess it first for recipe text retrieval rather than introducing an unrelated framework.

## Version policy

The documentation-agent example declares Pydantic AI >=1.59.0; the article project declares >=2.49.0. These are minimum constraints, not evidence that both projects run the same version. Select and lock one tested dependency set during migration. Do not copy an existing virtual environment or its secrets.

## Current implementation

The library uses Streamlit, Pydantic schemas, SQLite, Pillow validation and uv.
Five Pydantic AI agents support extraction, ingredient structuring, recipe finding,
meal proposals and independent extraction judging. The planner has four read-only
tools; explicit user confirmation commits validated additions. Pantry-aware
groceries use deterministic arithmetic. Tests use pytest, AppTest and offline
TestModel/FunctionModel; no asynchronous test plugin is currently required.

Independent extraction/finder/planning evaluations preserve inputs and results.
Logfire instrumentation excludes prompt/image content; local planning activity
records operational metadata. Demo data can be reproduced without private recipes.
Deployment, sign-in and quantity-aware stock accounting remain future work.
See README.md for current commands and limitations.

Project commands:

```sh
uv sync
uv run streamlit run app.py
uv run pytest
```
