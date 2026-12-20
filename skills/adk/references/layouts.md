# Layouts: what ADK accepts, and where eval files belong

## The four shapes the loader accepts

`adk web`, `adk run` and `adk eval` all resolve an agent the same way. Under an
*agents directory*, any of these is loadable, and `{name}` becomes the
`app_name` the CLI uses:

```
{agents_dir}/{name}/agent.py          module {name}.agent
{agents_dir}/{name}.py                module {name}
{agents_dir}/{name}/__init__.py       package {name}
{agents_dir}/{name}/root_agent.yaml   YAML config agent
```

Inside the module, `AgentLoader` — which is what `adk web`, `adk run` and the dev UI use — looks for exactly two names, in order:

1. **`app`** — an `App` instance. Preferred: an `App` is how plugins, context
   caching, event compaction and resumability reach a run, including an eval run.
2. **`root_agent`** — a `BaseAgent` or a `BaseNode`, so a bare `Workflow` counts.

**`get_agent_async` is not one of them.** The async-factory fallback exists only in `cli/cli_eval.py` and `AgentEvaluator`, so a module that exports nothing but `get_agent_async` evaluates fine and then does not load in `adk web`, `adk run` or the dev UI's agent list. If you use the factory, also export `app` or `root_agent` — or accept that the agent is evaluable but not runnable.

**The directory name: letters, digits and underscores only.** `AgentLoader`
(2.9.2, 2.13.0 and 2.14.0) refuses an app whose directory name fails
`^[a-zA-Z0-9_]+$` (a hyphen, dot, space or non-ASCII letter) with
`ValueError: Invalid agent name: 'my-agent'. Agent names must be valid Python
identifiers (letters, digits, and underscores only).`, though `list_agents()` still
lists it. On 2.13.0 `adk create my-agent` writes that directory and `adk run
my-agent` then fails (measured); 2.14.0 (`3655990f6`) refuses the name
in `adk create`, and keywords too, which the loader itself still accepts, like
digit-leading names. `discover.py` and `lint_agent.py` report `ENV015` (error for a name the loader refuses, info for a keyword or leading digit). Rename the directory, and the
`app_name` in any evalset or test that names it.

`adk eval` takes the **agent directory**, not a file:

```bash
adk eval path/to/my_agent path/to/my_agent/cases.test.json
```

`.env` is read from beside the agent package, so credentials are per-agent.

**Two more files the CLI picks up by convention.** `services.yaml` (or
`services.yml`, entries of `scheme`, `type` — `session`, `artifact`, `memory`
or `task_store` — and `class`) and `services.py` (factories registered through
`google.adk.cli.service_registry.get_service_registry()`) register custom
services under a URI scheme, so `--session_service_uri mysession://...` reaches
your class; `adk run` looks in the agent directory, `adk web` and
`adk api_server` in the agents root, and the docs name no other command. And on
2.13+ `adk web` seeds every explicitly created session from
`<agents_dir>/<app>/initial_state.json`.

**Evals live in Python whatever ships.** ADK also exists for Go, Java,
TypeScript and Kotlin, but Python is the reference implementation and the one
with the evaluation tooling, so a project whose production service is in another
language still keeps its evalsets, configs and this plugin's gates beside a
Python build of the agent.

## The two project conventions

### Recipes layout (what this plugin scaffolds by default)

```
my_project/
  app/
    __init__.py            from .agent import app, root_agent
    agent.py               root_agent = ...;  app = App(name="app", root_agent=root_agent)
    tools.py  schemas.py
  tests/
    eval/
      eval_config.json
      evalsets/happy.evalset.json
      test_eval.py         pytest wrapper around AgentEvaluator
  .env  .env.example  pyproject.toml
```

Run it with `adk eval my_project/app <evalset> --config_file_path my_project/tests/eval/eval_config.json`.

**The config must be passed explicitly here.** `adk eval` only auto-discovers a
config when it is named `test_config.json` *and* sits next to the single evalset
file you passed. A config under `tests/eval/` is never found by itself, so a
command that omits `--config_file_path` silently falls back to the default
criteria — `tool_trajectory_avg_score 1.0` and `response_match_score 0.8` — and
the wording metric starts failing cases you never meant to score.

### Flat layout (what `adk create` produces)

```
my_agent/
  __init__.py              from . import agent
  agent.py                 root_agent = Agent(...)
  cases.test.json
  test_config.json
  .env
```

Run it with `adk eval . my_agent/cases.test.json` from the parent directory; the
config beside the evalset is picked up automatically.

## The `adk-recipes` repository: three layers

`google/adk-recipes` (Google's sample repo, and the source of the recipes layout
above) is organised in three layers, and each layer evaluates differently:

| Layer | Holds | Evaluation |
|---|---|---|
| `core/` | reference patterns, one project per recipe (`core/python/<recipe>/`) | varies: ADK evalsets under `tests/eval/evalsets/` (`adk eval`), agents-cli datasets under `tests/eval/datasets/`, or none (a trace grader) |
| `plugins/` | installable vertical skills: `plugins/<plugin>/plugin.json` plus `skills/<skill>/{SKILL.md, README.md, EVAL.yaml, scripts/, references/, assets/}` (Agent Plugins v1.0.0) | one `EVAL.yaml` per skill: judge rubrics plus deterministic assertions |
| `contrib/` | deployable services in several languages | runnability tests; evals vary by recipe |

Every recipe also ships a `manifest.yaml`, an `AGENTS.md`, a `README.md` and a runnability test. Plugin skills are installed into a coding agent with `npx skills add google/adk-recipes --skill <name>`; they are **not** ADK `SkillToolset` skills. Their `SKILL.md` names carry a prefix the directory does not (`retail-product-search` in `skills/product-search/`), so ADK's `load_skill_from_dir` raises `Skill name ... does not match directory name` on them (measured on 2.12.0).

**What this plugin does with each.** `discover.py` and `inventory.py` treat a `core/` recipe as a recipes-layout project. A `plugins/*` skill layer is not an agent, so discovery reports `ENV014` (info: an Agent-Plugins layer with `plugin.json`, `skills/*/SKILL.md` and `EVAL.yaml`) instead of the `ENV011` "no agent" error, and records the layer as the `plugin_layer` fact (skills and their `EVAL.yaml` files); `inventory.py` lists it after the agents with cases, rubric lines and assertion types per skill. `/adk:eval-review`'s `validate_eval_yaml.py` checks an `EVAL.yaml`; nothing in this plugin runs one, and neither does the recipes repository: its `tools/run_plugin_eval.py` (`9472726a7`) scores the file's shape, not the skill (`/adk:eval-create` `managing-evalsets.md` has the shape and the scorer).

**Horizon as the worked example.** `core/python/long-horizon-harness` has the recipes' most complete suite, and since `af088392` it runs on **two runners**, split by whether anything before the graded turn had to run. Two replay suites stay ADK evalsets for `adk eval` (`tests/eval/evalsets/`: `memory_recall`, 8 cases, because recall only means something across a session boundary; and `daily_news_bot_journey`, 1 case, whose first turn creates a row the second edits), run with `uv run adk eval tests/eval/horizon_eval tests/eval/evalsets/<name>.evalset.json --config_file_path tests/eval/eval_config.json` — `horizon_eval/` is a two-line shim because `horizon/__init__.py` deliberately does not import `agent`. The other 69 cases moved to `agents-cli eval` datasets (below). Its `AGENTS.md` keeps the line this plugin draws too: pytest for code correctness, evals for model behaviour.

**The agents-cli dataset layout, a neighbour.** `tests/eval/datasets/*.json` (Agent Platform `EvaluationDataset` cases: `eval_case_id`, `prompt`, per-case `rubric_groups`) and `tests/eval/eval_config.yaml` (`metrics_to_run`, plus `custom_metrics` entries with `metric_spec_parameters` or a `custom_function_file` for a custom judge) are read by `agents-cli eval run|generate|grade`, not by `adk eval`. `eval grade` reports scores only, so the recipe applies its 0.8 pass threshold afterwards with `scripts/eval_gate.py`. `discover.py` lists the datasets as `agents_cli_datasets` with a note that they are not ADK evalsets, and the YAML config under `layout.foreign_configs` (`validate_config.py` says `CFG002`, "not an ADK eval config"); neither is read or validated; `/adk:eval-analyze` `improvement-loop.md` maps that loop onto this plugin's scripts.

**Not every `core/` recipe has evalsets.** `core/python/ambient-quality-agent` (AQuA, v0.5.0 since `c003b3c4`) is a src-layout agents-cli project (`agents-cli-manifest.yaml` names `agent_directory: src/ambient_quality_agent`; `google-adk>=2.13.0`) that runs beside a production agent and grades its traces from BigQuery, Cloud Telemetry, Cloud Logging or trajectory files, tracking recurring defects as insights; it passes its own GCS-backed A2A task store rather than the in-memory default. It has no `*.evalset.json`, no `test_config.json` and no `google.adk.evaluation` import. `discover.py` reports layout style **`src`**: when the only loadable child is `src/`, the agent package is the one `agents-cli-manifest.yaml` names (`agent_directory: src/<pkg>`), else the single `src/<pkg>/agent.py`; `adk` commands then take `src/` as the agents dir and `<pkg>` as the app name. For AQuA that is `ambient_quality_agent`, while its `App` is named `aqa`, so discovery also notes the mismatch (`ENV013`, info). No eval files is correct here, not a gap.

**Two agents-cli suites and offline grader tests.** `core/python/adk-voice-agent`
(a Gemini Live agent, `google-adk>=2.13.0,<2.14.0`) has no ADK evalset either. Its
suites split where the voice agent hands work to background coding threads:
`tests/eval/datasets/system1.json` (29 cases) grades the voice agent through
`agents-cli eval generate --mode adk_live` against a scripted computer, and
`system2.json` (13 cases) grades the threads on Docker computers, each with its own
agents-cli YAML config (`tests/eval/eval_config_system1.yaml`,
`eval_config_system2.yaml`). `make test` runs offline and proves every
deterministic grader can fail on a known-bad trace. `discover.py` lists both
datasets as `agents_cli_datasets` and names both configs; neither is an ADK eval
file. The design is in `/adk:eval-simulation` `user-simulation.md`.

## Where eval files must not go

`tests/*.json` and `tests/**/spec.yaml` are already claimed:

- **`adk test`** collects `tests/*.json` as recorded-interaction replays. An
  evalset dropped directly into `tests/` is collected, found to have no `events`
  key, and **skipped** — `pytest.skip`, not a failure. That is the worse
  outcome: the run is green and the file never executed, so nobody notices for
  months.
- **`adk conformance test`** collects `tests/**/spec.yaml`.

So: evalsets in `tests/eval/evalsets/`, conformance specs in
`tests/conformance/<case>/spec.yaml`, and nothing loose in `tests/`.

## File naming

| Pattern | What it is |
|---|---|
| `*.evalset.json` | an eval set, usually multi-turn; what the dev UI writes |
| `*.test.json` | an eval set too, and the only pattern `AgentEvaluator.evaluate(<dir>)` scans when given a directory |
| `test_config.json` | criteria, auto-discovered beside a single evalset |
| `eval_config.json` | criteria, must be passed with `--config_file_path` |

`eval_set_id` must match `^[a-zA-Z0-9_]+$` when ADK writes the file — no dashes,
no dots. Use the filename stem.

## The `app_name` rule

`session_input.app_name` in each eval case names the session the eval runs in.
The eval runner takes its own `app_name` from that session, so a value that
differs from the agent's directory **does not break the run**. What it does
affect:

- `app:`-prefixed state, memory and artifacts are scoped by that name, so a
  mismatch means the run reads and writes a different scope than production;
- ADK compares the runner's `app_name` with the directory the agent was loaded
  from and appends a mismatch hint to error messages, which makes debugging noisier.

With no `session_input` at all, the case runs as app `EvaluationGenerator` and
user `test_user_id`.

Recommended: set `session_input.app_name` to the agent directory name, which is
also what the results file is named after. When the module exports
`App(name=...)`, keep the two the same and the question disappears.

## YAML config agents

`root_agent.yaml` is still loadable. 2.13.0 promoted the `AGENT_CONFIG` feature flag to stable, so its "feature is enabled" warning is gone — but through 2.13.0 the loader (`AgentLoader._load_from_yaml_config`) still prints `[EXPERIMENTAL]` (2.14.0 drops that decorator, `c54b253eb`; the `LlmAgentConfig is deprecated` DeprecationWarning stays on every version), the docs still label Agent Config experimental, and the config classes behind it (`AgentConfig`, `LlmAgentConfig`, ...) are marked `@deprecated` in the library. `ADK_SUPPRESS_EXPERIMENTAL_FEATURE_WARNINGS=1` silences the loader warning, not the deprecation. Treat an existing one as something to migrate to code (`AGT050`); do not start a new agent that way. 2.14.0 (`1c7e8f76b`) also widens the list of modules a config may not reference (`/adk:agent-create` `app-and-plugins.md`). Check a tool's `args:` block by hand: through 2.17.1 an unknown key there (a typo such as `bypass_multi_tool_limit`) is dropped without an error and a value of the wrong type is kept as written (`"yes"` stays a string), so the agent loads without the setting; main after 2.17.1 (`cb2629cf9`) validates the arguments and refuses unknown ones with `ValueError`, which will break such a config on upgrade.

---

Sources: `adk-python: cli/utils/agent_loader.py` (`app` then `root_agent` only),
`cli/cli_eval.py` (the `get_agent_async` fallback),
`cli/cli_tools_click.py` (eval command and `_resolve_eval_config_file_path`),
`cli/agent_test_runner.py`, `evaluation/evaluation_generator.py`, `runners.py`,
`cli/utils/agent_loader.py` (`_VALID_AGENT_NAME_RE`) and `cli/cli_create.py`
(`3655990f6`, in 2.14.0), the name rule measured on 2.9.2, 2.13.0 and 2.14.0,
`evaluation/local_eval_sets_manager.py`, `apps/app.py`;
`adk-docs: docs/evaluate/index.md`, `docs/agents/config.md`,
`docs/agents/service-registration.md` (new at `cc53b6c14`); `cli/dev_server.py`
(`initial_state.json`, `3c8c63e`, in `v2.13.0`); the YAML-loader warning and the
`AGENT_CONFIG` stage measured on 2.9.2, 2.12.0 and 2.13.0, the warning's absence on 2.14.0. Python as the home of
evaluation: Karl Weinmeister, "One Agent Development Kit, five languages", Google
Cloud blog, 2026-10-13,
https://cloud.google.com/blog/topics/developers-practitioners/one-agent-development-kit-five-languages.
The three layers:
Ippolito and Saadati, "Three layers, one repo: a tour of google/adk-recipes",
Google Developers Blog, 2026-10-15,
https://developers.googleblog.com/three-layers-one-repo-a-tour-of-googleadk-recipes/
(paraphrased); checked against `adk-recipes` `665f7b2a1` (the voice recipe at
`584a7e634`: `core/python/adk-voice-agent/{docs/evals.md,tests/eval/}`)
(`docs/recipe-handbook/plugins.md`, `plugins/retail/`,
`core/python/long-horizon-harness/{AGENTS.md,tests/eval/,scripts/eval_gate.py}`
after `af088392`, `core/python/ambient-quality-agent/{README.md,pyproject.toml,agents-cli-manifest.yaml}`, re-read at `c003b3c4` for v0.5.0).
The dataset and config split: Ippolito and Secchi, "Hill-Climbing Agent Quality
with Agents CLI Evaluation", Google Developers Blog, 2026-10-28,
https://developers.googleblog.com/hill-climbing-agent-quality-with-agents-cli-evaluation/. YAML tool arguments: `tools/base_tool.py` (`BaseTool.from_config`), `GoogleSearchTool` with a `ToolArgsConfig` measured on 2.16.1, 2.17.1 and main `0a39bd4e6` (`cb2629cf9`).
