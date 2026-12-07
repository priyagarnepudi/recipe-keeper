# Monitoring

Verification status, December 4, 2026: the demo-only four-tool smoke check completed
an SDK flush. Three live planning evaluations also retained local model/tool timing
and usage records. Remote dashboard inspection remains unverified because the
available browser session requires Logfire sign-in. A completed flush or local
record alone does not establish that a particular remote trace is visible.

Recipe Keeper uses Pydantic AI instrumentation with Logfire, plus local operational
records for meal planning. Observability does not require storing recipe text or
pantry prompts in telemetry.

## Local planning activity

Open **Meal planner → Suggest meals with AI → Recent planning activity**.
Each completed or failed planning attempt records:

- Operation, timestamp, model and status.
- Elapsed time and known input/output tokens.
- Tool names, duration and success/error status.
- Exception type on failure, without raw provider messages.

Records live in `data/monitoring/<run-id>.json`, under `RECIPE_DATA_DIR` when set.
They do not contain requests, recipe content, credentials or full model responses.
Failed model calls may have unknown token usage. Dollar cost is not estimated.
Planning evaluation reports separately preserve their fixed inputs and outputs.

## Remote Logfire setup

1. Create or select your Logfire project and obtain a write token following the
   [official write-token guide](https://pydantic.dev/docs/logfire/manage/create-write-tokens/).
2. Set `LOGFIRE_TOKEN` in this project's local `.env`, never in committed code.
3. Restart Streamlit so its cached configuration loads the updated token.
4. Generate one meal proposal, or run the demo-only smoke check below.
5. In your Logfire project, inspect service `recipe-keeper` and find the
   `meal planning` trace. Expand model and tool spans. Review duration, usage,
   retries and exceptions; check that prompt/image content is absent.

Remote reporting is enabled only when this application sees `LOGFIRE_TOKEN`.
All agents use `InstrumentationSettings(include_content=False,
include_binary_content=False)`. Planner tool spans identify the tool but do not
attach its input/output payload. Local credentials and `data/` are Git-ignored.
See the [official configuration reference](https://pydantic.dev/docs/logfire/manage/configuration/)
for provider configuration details.

## No-OpenAI instrumentation smoke check

```sh
uv run --locked python -m monitoring --smoke-check
```

This sends a trace named **recipe keeper monitoring smoke** using hand-authored
demo inputs and a simulated Pydantic AI FunctionModel. All four planning tools run;
there is no OpenAI model call and no meal plan is saved. It can incur telemetry
usage on the configured Logfire account. Its local model name identifies the
simulation. `flush_completed=true` means the SDK flush finished; confirm delivery
and the tool spans in the Logfire interface before treating remote visibility as
verified. It is not a model-quality evaluation.

To view local activity from the terminal:

```sh
uv run --locked python -m monitoring
```

## Troubleshooting

If traces are absent, verify the token belongs to the project you are viewing,
save `.env`, restart the app, and check network access. A missing token leaves
remote export off; local planning activity still works. An empty pantry does not
prevent planning, but it prevents meaningful pantry-based stock exclusions. Do
not enable content capture just to diagnose connectivity.
