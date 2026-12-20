# Environment: backends, credentials, and finding a Python that can run ADK

## Two backends

ADK loads `.env` from beside the agent package, so this is per-agent
configuration, not global.

### Vertex AI (this plugin's default)

```dotenv
GOOGLE_GENAI_USE_VERTEXAI=TRUE
GOOGLE_CLOUD_PROJECT=my-project
GOOGLE_CLOUD_LOCATION=us-central1
MODEL_NAME=gemini-flash-latest
```

Authentication is Application Default Credentials: `gcloud auth
application-default login` locally, Workload Identity Federation in CI. Required
for the metrics that call the Vertex AI Gen AI Evaluation Service.

### Gemini API (AI Studio)

```dotenv
GOOGLE_API_KEY=...
MODEL_NAME=gemini-flash-latest
```

Enough for judge-model metrics, and enough for the Vertex-served ones too:
`safety_v1`, `response_evaluation_score` and the `multi_turn_*` metrics go
through the Vertex AI evaluation service, whose facade reads `GOOGLE_API_KEY`
first and only falls back to a project and location. What you give up without a
project is not those metrics but the Vertex-hosted session, memory and artifact
services, Workload Identity in CI, and per-project quota and billing.

## Which metrics need what

| Metric group | Needs |
|---|---|
| `tool_trajectory_avg_score`, `response_match_score` | nothing; no model calls |
| `final_response_match_v2`, `rubric_based_*`, `hallucinations_v1` | any backend that serves the judge model |
| `safety_v1`, `response_evaluation_score`, `multi_turn_*` | the Vertex evaluation service: `GOOGLE_API_KEY`, **or** project + location with ADC (key wins when both are set) |

## Model policy

- Read the id from the environment: `MODEL_NAME`, defaulting to
  `gemini-flash-latest`. A hardcoded dated id pins the agent to a model that
  will be retired.
- `gemini-2.0-flash` and `gemini-2.5-flash` are treated as **retiring** by this
  plugin, which warns on them. The source is `adk-recipes: AGENTS.md`, not ADK —
  ADK still ships `gemini-2.5-flash` as the judge and simulation default. Replace
  them when you touch the file; do not treat one as a broken agent.
- Preview ids (`...-preview`, `...-exp`) disappear without notice; fine for an
  experiment, wrong for anything committed.
- **Always set `judge_model` explicitly in an eval config.** Left unset, the
  judge defaults to `gemini-2.5-flash` — the retiring id above — and to
  `num_samples: 5`, five judge calls per invocation.

## Optional dependency

Evaluation lives behind an extra:

```bash
pip install "google-adk[eval]==2.17.*"     # the target (2.17.1 today); 2.9 stays compatible
```

2.17.1 (2026-12-17, `a30fa28f4`) is the current release: 2.17.0 plus the unnumbered
`-latest` aliases counted as current Gemini (`8921b94f3`: `AGT099`, `SIM035`) and a
session id header for LiteLLM proxy models. 2.17.0 (2026-12-17, `afe0a2529`) carries
every fix tracked as main after 2.16.1 (`AGT092`-`AGT095`, `AGT097`, `EVS126`);
`adk eval --help` is unchanged and result files load both ways between 2.16.1 and
2.17.1. 2.16.1 (2026-12-10, `cac3311a4`): Gemini 4 Live routing, mTLS and token
reloads, nothing in `evaluation/`, `cli/`, `workflow/` or `plugins/`. 2.16.0
(2026-12-03, `90c839560`): frozen `Workflow.retry_config` (`AGT091`), judge labels
read case-insensitively by `final_response_match_v2` (`CFG080` for older runners),
the pytest detail-table fix (`ENV016`), `GroundingPlugin`, the grid-search optimizer.
2.15.1 (2026-11-24, `4798b7fe4`) was a four-fix patch on 2.15.0: Claude sampling
settings (`AGT090`), dynamic-instruction routing limited to models that handle it,
the streamed `RemoteA2aAgent` persistence reverted, malformed Apigee tool calls
reported as `MALFORMED_FUNCTION_CALL`. 2.15.0 (2026-11-19, `802db43ab`) carried
every main fix cited before it (pass@k criteria, `tool_parameter_match`, the
trajectory and per-turn rubric fixes). 2.14.1 (2026-11-12) added only an Agent
Engine tracing fix (`87e53990a`). Notes marked "main after 2.17.1" are not released.
2.15.1 pins `google-genai>=2.34,<3`; 2.16.0 (`163bfc068`) through 2.17.1 allow `<4`,
yet `google-adk[eval]==2.17.*` still resolves google-genai 2.34.x, because the
extra's `google-cloud-aiplatform` (2.11.0 through 2.13.0) caps it below 3; only an
install without the extra takes 3.x. `anthropic` is in no `eval` install: a Claude
agent needs it added (a fresh install gets 2.x, `/adk:agent-review` `model-policy.md`).

**tabulate for the pytest path (`ENV016`).** The `eval` extra asks only for
`tabulate>=0.9`. With 0.9.x pinned or locked, `AgentEvaluator`'s detail table
raises `TypeError: NoneType takes no arguments` after scoring on every run of
2.10.0-2.15.1 (2.9.x only when a metric scores no invocation), so a pytest eval
loses its verdict and CSV. `check_env.py` notes it (its `--json` runner carries
`tabulate_version` and `detail_table_fixed`, true when the installed
`agent_evaluator.py` has the empty-cell fix); discovery and `run_pytest_eval.py` raise `ENV016` (warn with a pytest eval file,
info otherwise; silent from tabulate 0.10.0 and on 2.16.0, `0cbbe7ca4`). `adk eval` is unaffected
(`/adk:eval-run` `pytest-agent-evaluator.md`).

**The Visual Agent Builder is gone in 2.15.0** (`e2a21ac23`, `c890aa317`):
`google.adk.cli.built_in_agents` no longer imports, the `adk web` routes
`/dev/apps/{app_name}/builder`, `.../builder/save` and `.../builder/cancel` are
removed, and app names starting with `__` are reserved (the loader rejects
them, the API answers 404). `ADK_ALLOW_REMOTE_AGENT_BUILDER` keeps its name and
still guards the remaining mutating `/dev` routes. adk-docs (`1fb25c4db`) now
marks its Visual Builder page deprecated too.

`google.adk.evaluation` swallows the `ImportError` when the extra is missing, so
the package imports fine and `AgentEvaluator` simply is not exported. The CLI
reports it properly; a script that imports the module may not.

2.13 adds an `[otel]` extra (OTLP exporter plus GenAI, gRPC and httpx
instrumentation) for exporting traces; 2.14 adds `[teams]` and `[fsspec]`.
Environment variables worth knowing:

- `ADK_SUPPRESS_EXPERIMENTAL_FEATURE_WARNINGS=1` silences the `[EXPERIMENTAL]`
  warnings. Through 2.13.0 they cover YAML agents, environment and user
  simulation, rubric and judge metrics, resumability, compaction and context
  caching; 2.14.0 graduates all of those (the YAML loader's warning is gone too),
  but 48 `@experimental` APIs still warn, so the knob still matters. It does not
  silence `DeprecationWarning: LlmAgentConfig is deprecated`, which no
  `ADK_SUPPRESS_*` does. `check_env.py` reports it.
- `ADK_SUPPRESS_A2A_EXPERIMENTAL_FEATURE_WARNINGS=1` silenced the warning that
  constructing `RemoteA2aAgent` or `A2aAgentExecutor` prints through 2.13.0; A2A
  is stable from 2.14.0 (`95d4a5660`), where the variable is still read but a
  no-op. `check_env.py` reports it when set, never suggests it.
- **Feature toggles for promoted features are ignored from 2.14.0** (`799fc94`):
  for the 16 features 2.14.0 made stable, `ADK_DISABLE_<FEATURE>`,
  `override_feature_enabled` and `--disable_features` are silently ignored, so a
  test that switched one off to reproduce old behaviour needs another way.
- `ADK_TELEMETRY_SCHEMA_VERSION_OPT_IN=otel_semconv_1_36` restores the pre-2.13
  span names (`/adk:agent-debug` `evidence.md`). From 2.15.0,
  `ADK_DEBUG_ERRORS=1` brings back exception text in A2A and `/trigger/*`
  responses (`d61f4281d`).

## Startup and the first request (2.12+)

2.12.0 made two things cheaper (`1754b3eeb`, an agent-generated change; see
Weale, Yang and Biernat below). Importing the agent and runner classes
(`from google.adk import Agent, Runner`) no longer pulls in FastAPI, Starlette,
OpenTelemetry, tracing or the live flow; they load on first use. A bare
`import google.adk` was already lazy and is unchanged. And
`InMemorySessionService` copies only the events a call returns, with a cheaper
copier, so preparing a turn in a long in-memory session costs less; database,
SQLite, Firestore and Redis stores read from storage and are unaffected.
Because the deferred modules load during the first turn, time from a fresh
process to the first model request did not move: on a server, send one warm-up
request before taking traffic, and in a latency eval discard the first turn of a
fresh process or warm it up the same way on both sides of a comparison.

## Picking an interpreter

Nothing in this plugin assumes the Python running it can import `google.adk`.
Scripts that need ADK resolve a runner in this order:

1. **`$ADK_PYTHON`** — an explicit interpreter path. Set this when you know best.
2. **A virtualenv at or above the agent** — `.venv/bin/python`, `venv/bin/python`.
3. **The interpreter that owns an `adk` on `PATH`**.
4. **`uv run --with "google-adk[eval]==2.17.*" python`** — installs into a
   throwaway environment. Needs `uv` (`brew install uv`).

If none resolve, do not guess: report it and give the fix.

```bash
# verify by hand
python3 -c "import google.adk; print(google.adk.version.__version__)"

# a project venv, when uv is unavailable
python3 -m venv .venv && .venv/bin/pip install "google-adk[eval]==2.17.*"
ADK_PYTHON=.venv/bin/python python3 <script>
```

A candidate found by path alone is reported as **unverified** until ADK has
actually been imported with it. Treat unverified as unknown. A git-main install
reports `2.17.1` too (main's `version.py` was merged back from the release), and
the checks then treat it as 2.17.1, warning about bugs main has already fixed. Ask
which build it is before reading a "main after 2.17.1" note as present, and pass
`--adk-version main` to the checks for a main build.

## Eval result storage

Local by default: `<agent_dir>/.adk/eval_history/*.evalset_result.json`, which
`adk create` gitignores along with `.env`. `adk eval --eval_storage_uri
gs://bucket/prefix` moves eval sets and results to Cloud Storage instead — useful
when CI and humans need to read the same history, and it needs the same ADC as
any other GCS access.

**From 2.14.0** `--eval_storage_uri file:///abs/path` and an
`ADK_EVAL_STORAGE_URI` variable (flag wins, then the variable, then `agents_dir`)
keep evals outside a read-only agents directory (`ff66b1f17`); on 2.13.0 the
`file://` form raises `ValueError: Unsupported evals storage URI` and the
variable is ignored, so `check_env.py` does not treat it as a knob. `adk deploy`
gains `--python_version` (all four targets, default 3.11; on `agent_engine` the
`.agent_engine_config.json` value when set) and `--extra_packages` that
pip-installs wheels, sdists and `pyproject.toml` projects (`bd77f3f2c`,
`e3d0ec926`); `/adk:eval-run` `cli-reference.md` has the detail.

Import the BigQuery toolset from `google.adk.integrations.bigquery`:
`google.adk.tools.bigquery` is a deprecated shim that warns on 2.9.2 and 2.14.0.
There is no `google-adk[gke]` extra; the GKE code executor needs `[extensions]`.
Hosting a long-running agent yourself (GKE, Cloud Run) is sized per open
session, not per request: keep session state in a persistent session service so a
suspended or rescheduled process loses nothing, and measure prompts per hour from
the gateway logs over a week before choosing where sessions live
(`/adk:agent-create` `state-and-memory.md`).

## Naming the app directory

`adk create <name>` names the directory, and the directory name is the app name
every later command loads. Keep it to letters, digits and underscores
(`claims_agent`, not `claims-agent`): `AgentLoader` refuses anything else with
`ValueError: Invalid agent name` on 2.9.2 through 2.14.1, yet 2.13.0's `adk create`
writes such a directory without complaint (measured). 2.14.0 (`3655990f6`) refuses
it in `adk create`, along with Python keywords: `Invalid agent name 'my-agent':
must be a valid Python identifier` (exit 2).
`discover.py` reports the directory as `ENV015` (`layouts.md`).

**Credentials for an agents-cli project.** A recipe such as
`core/python/adk-voice-agent` keeps its evals in `agents-cli` datasets, not ADK
evalsets (two suites, `system1.json` and `system2.json`): both suites need
`GOOGLE_CLOUD_PROJECT` and ADC in `.env` (the second also Docker), while its
`make test` grader tests run offline with no credentials. `check_env.py` checks
the ADK side only.

---

Sources: `adk-python: cli/utils/envs.py`, `evaluation/vertex_ai_eval_facade.py`
(credential order), `evaluation/constants.py`,
`evaluation/__init__.py`, `evaluation/eval_metrics.py` (`JudgeModelOptions`),
`cli/cli_create.py`, `cli/utils/evals.py`, `pyproject.toml` (`[eval]` extra; the
`[otel]` extra read in the 2.13.0 wheel's `METADATA`), `utils/env_utils.py`,
`telemetry/_schema_version.py` (2.13.0); `cli/utils/_eval_storage.py`,
`cli/cli_deploy.py` (in 2.14.0); `cli/utils/agent_loader.py` (name check measured
on 2.9.2, 2.13.0 and 2.14.0) and `cli/cli_create.py` (`3655990f6`, `adk create`
measured on 2.13.0 and 2.14.0); `utils/feature_decorator.py`, `utils/env_utils.py`,
`features/_feature_registry.py` (48 `@experimental` decorations counted on 2.14.0,
121 on 2.13.0; `799fc94`); the 2.14.0 wheel's `METADATA` (extras); `adk-recipes: core/python/adk-voice-agent/docs/evals.md` (`584a7e634`);
`adk-docs: docs/evaluate/criteria.md`, `docs/get-started/*`; A2A and YAML warnings: `a2a/experimental.py` measured on 2.9.2, 2.13.0 and
2.14.0 (on instantiation, silenced by the variable through 2.13.0, absent on 2.14.0;
`95d4a5660`). Startup: `1754b3eeb` (in `v2.12.0`), module loading measured on 2.9.2
and 2.13.0 after `from google.adk import Agent, Runner`; Weale, Yang and Biernat,
"Optimizing a 200,000-line Python codebase overnight with Gemini 4 Argon", Google
Developers Blog, 2026-10-13,
https://developers.googleblog.com/optimizing-a-200000-line-python-codebase-overnight-with-gemini-4-argon/
(paraphrased; no figures reproduced);
`adk-recipes: AGENTS.md` (model deprecations), recipe `.env.example` files;
`adk-docs: docs/api-reference/cli/` (`2af9bb10d`, the `agent_engine` default),
`docs/integrations/bigquery.md` and `gke-code-executor.md` (`ba6f5f826`; the shim warning measured on 2.9.2 and 2.14.0).
Session hosting: Drake Williams and Ivan Nardini, "Agents are sessions, not requests: size GKE node pools for AI agent sessions", Google Developers Blog, 2026-11-16, https://developers.googleblog.com/agents-are-sessions-not-requests-size-gke-node-pools-for-ai-agent-sessions/ (no ADK content; credited for the measurement advice; paraphrased, no figures reproduced).
2.14.1: `git diff v2.14.0 v2.14.1 -- src` (tag `ae1265b13`) touches only `cli/api_server.py` (`87e53990a`) and `version.py`. 2.15.0: tag `v2.15.0` = `802db43ab`, forked from main at `ecc6b6e01`; main then read at `2b90353cd`. 2.15.1: tag `v2.15.1` = `4798b7fe4` (2026-11-24), `v2.15.0` plus `debf43da4`, `347dca6b2`, `c4bdc846f`, `6a4ba6adf` and the release commit, on the branch that forks at `ecc6b6e01`, merged back by `4e3aff79a`; main read at `bee78e7ce` and again at `a7a1f24f5` (2026-12-01, no new tag), whose `version.py` reads 2.15.1; `pyproject.toml` pins at both (`163bfc068`); `anthropic` only in the `all`, `extensions` and `test` extras. `ENV016`: `evaluation/agent_evaluator.py` `_print_details`, the `tabulate>=0.9` extras pin at `v2.15.1`, tabulate 0.9.0 and 0.10.0 measured on 2.9.2 and 2.11.0-2.15.1 and main `a7a1f24f5` (`0cbbe7ca4`). Agent Builder removal: `cli/built_in_agents/`, `cli/api_server.py` (`e2a21ac23`) and `cli/dev_server.py` (`c890aa317`; the `ModuleNotFoundError` measured on 2.15.0, the import on 2.14.1); `adk-docs: docs/visual-builder/index.md` (`1fb25c4db`). 2.16.0: tag `v2.16.0` = `90c839560` (2026-12-03), 75 commits after `v2.15.1`, forked from main at `5697bbd80`; main read at `b454d287d` (12 commits after the fork) and again at `edf3caa80` (2026-12-08, 49 after it, no new tag), `version.py` 2.16.0 at both; `pyproject.toml` at the tag (`google-genai>=2.34,<4`); `pip install "google-adk[eval]==2.16.0"` measured to resolve google-genai 2.34.0 (`google-cloud-aiplatform` 2.11.0 requires `<3.0.0`), and the 2.16.0 runner probed with `detail_table_fixed` true. 2.16.1: tag `v2.16.1` = `cac3311a4` (2026-12-09), `v2.16.0` plus `3e4a6a732`, `2cd85304c`, `7296be460`, same fork point; `git diff v2.16.0 v2.16.1` empty under `evaluation/`, `cli/`, `workflow/`, `plugins/`; main read at `ca937f769` and `328df69ee` (2026-12-15), `version.py` 2.16.1; `pip install "google-adk[eval]==2.16.1"` measured to resolve google-genai 2.34.0 with `google-cloud-aiplatform` 2.12.0 (still `<3.0.0`), tabulate 0.10.0, and the runner probed as 2.16.1 with `detail_table_fixed` true. 2.17.0: tag `v2.17.0` = `afe0a2529` (2026-12-16), main up to the fork `a293753e4` plus four cherry-picks; 2.17.1: tag `v2.17.1` = `a30fa28f4`, `v2.17.0` plus `8921b94f3` and `012496b02`; main read at `0a39bd4e6` (2026-12-18), `version.py` 2.17.1; `pip install "google-adk[eval]==2.17.1"` measured to resolve google-genai 2.34.0 with `google-cloud-aiplatform` 2.13.0 (still `<3.0.0`), tabulate 0.10.0, the runner probed as 2.17.1 with `detail_table_fixed` true, and `adk eval --help` byte-identical to 2.16.1.
