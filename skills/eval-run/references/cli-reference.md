# `adk eval` and its neighbours

## `adk eval`

```
adk eval AGENT_MODULE_FILE_PATH [EVAL_SET_FILE_PATH_OR_ID ...]
         [--config_file_path PATH]
         [--print_detailed_results]
         [--eval_storage_uri gs://BUCKET/PREFIX | file:///ABS/PATH]
         [--num_runs N] [--parallelism N]                  # 2.14.0+
         [--enable_features NAME,NAME] [--disable_features NAME,NAME]
         [--log_level debug|info|warning|error|critical]
```

The options are **identical on 2.9.2 through 2.13.0** (`--help` for `eval`, `run`, `web`, `conformance`, `eval_set`; 2.12.0 changed docstrings only, `d56a994`: `AGENT_MODULE_FILE_PATH` is the agent *folder*). **2.14.0 adds `--num_runs` and `--parallelism`** and lets `--eval_storage_uri` take `file://` (below); `--print_detailed_results` and `--eval_storage_uri` itself exist since 2.9.2.

| Argument | Notes |
|---|---|
| `AGENT_MODULE_FILE_PATH` | the agent **directory**, not a file |
| eval set paths | one or more; append `:id1,id2` to run selected cases |
| `--config_file_path` | required unless `test_config.json` sits beside a single evalset |
| `--print_detailed_results` | per-case detail, including actual versus expected; 2.15.0 prints the multi-run table and informational pass-k values without it |
| `--eval_storage_uri` | store eval sets and results in GCS instead of `.adk/eval_history/`; `gs://` only through 2.13.0, `file://` and the `ADK_EVAL_STORAGE_URI` fallback from 2.14.0 |
| `--num_runs N` (2.14.0+) | run every case N times in one call (≥ 1); overrides `multi_run_config.num_runs`; unset → once |
| `--parallelism N` (2.14.0+) | cases at once during inference and scoring (≥ 1); overrides the config's `parallelism`; unset → 4 |
| `--enable_features` / `--disable_features` | comma-separated experimental feature names, an alternative to the environment variables; from 2.14.0 the 16 promoted features ignore them silently |

### What it does not have

- **No gate before 2.13.0, and only a coarse one after.** Through 2.12.0 it prints the summary and returns 0 whether cases passed or failed (measured on 2.12.0). From 2.13.0 it exits 1 when a case fails or no case ran, and `NOT_EVALUATED` counts as failed (measured on 2.13.0). It still cannot gate on a pass rate, on regressions against a baseline, or on a budget. The printed summary puts everything not `PASSED`, including `NOT_EVALUATED`, in the failed column; only the result files tell them apart.
- **No `--num_runs` through 2.13.0.** Repetition there is either `AgentEvaluator(num_runs=...)`, which averages, or running the command again, which is what `run_evals.py --runs N` does on every version.
- **No case parallelism through 2.13.0.** Cases run 4 at a time (`InferenceConfig.parallelism` / `EvaluateConfig.parallelism`), only the programmatic path changes it: `adk eval --parallelism` stops with `Error: No such option '--parallelism'.`, and a top-level `"parallelism"` key is dropped silently whatever its value (measured on 2.9.2 and 2.13.0; `CFG077` warns). On 2.10+ a value below 1 raises ``ValueError: `parallelism` must be at least 1, got N.`` where 2.9.2 built a semaphore of 0 and hung forever.

## Config discovery

`test_config.json` is auto-discovered **only** when exactly one evalset *file* is passed and the config sits in the same directory. Several evalsets, or a config under `tests/eval/`, means passing `--config_file_path` explicitly. Without it, ADK silently uses its defaults — `tool_trajectory_avg_score` 1.0 and `response_match_score` 0.8 — and the wording metric starts failing cases nobody meant to score on wording.

## Managing eval sets from the CLI

```bash
adk eval_set create <agent-dir> <eval_set_id>
adk eval_set add_eval_case <agent-dir> <eval_set_id> \
    --scenarios_file scenarios.json --session_input_file session.json
adk eval_set generate_eval_cases <agent-dir> <eval_set_id> \
    --user_simulation_config_file config.json
```

`generate_eval_cases` uses the Vertex AI evaluation SDK, so it needs a project and location. See `/adk:eval-simulation`.

Which sub-command owns which flag is easy to get wrong, so: `--scenarios_file` and `--session_input_file` are **both required** by `add_eval_case` and exist nowhere else; `--user_simulation_config_file` is required by `generate_eval_cases`; `create` takes no options of its own. And `--sampler_config_file_path` / `--optimizer_config_file_path` belong to **`adk optimize`**, a top-level command for prompt optimization — not to `adk eval` and not to any `eval_set` sub-command.

## Running and inspecting

```bash
adk run <agent-dir> --jsonl "a request"     # structured events; without --jsonl, text only
adk run <agent-dir> --save_session          # writes the session for later capture
adk web <agents-dir>                        # dev UI: trace tab and eval tab
adk api_server <agents-dir>                 # same API, no UI, no /dev routes
```

**`initial_state.json` (2.13+, `adk web` only).** There is no flag: `adk web` reads `<agents_dir>/<app>/initial_state.json` whenever a session is created explicitly (the UI's new-session button, `POST .../sessions`) and merges it under the caller's state, so a key the caller sends wins. Sessions the runner creates on its own (`--auto_create_session`) are not seeded, and `adk api_server` never reads the file. A missing or malformed file logs a warning and seeds nothing. `adk run --state_file` (below) is the equivalent for the terminal.

`adk run` prints events to stdout and writes its log to `$TMPDIR/agents_log/agent.latest.log`; `adk web` does the opposite. The directory comes from `tempfile.gettempdir()`, so it is platform dependent — `/tmp` on Linux, a private per-user directory on macOS. Do not guess it: ADK echoes both the real filename and `To access latest log: tail -F <path>` at startup.

**`--state_file` (2.12+).** `adk run <agent-dir> --state_file state.json` seeds the session state from a JSON file (commit `c390266`, released in 2.12.0); it sits beside the older `--state '<json string>'`. On 2.9–2.11 the flag does not exist, so seed state with `--state`, an evalset's `session_input`, or the dev UI. This plugin's `run_jsonl.py` (`/adk:agent-debug`) passes `--state-file F` through as `--state_file` on a 2.12+ runner, and stops with exit 2 on an older runner or one whose version it cannot read. The 2.11.0 `adk run` help change was service-URI wording only (Agent Platform auto-detection, a `sqlite:///` memory-service URI).

On 2.12.0 `--print_detailed_results` prints readable text (`69c58ea`), judge requests run without automatic function calling (`cc339e0`), and eval session ids suit Agent Engine (`4368d68`).

### In 2.13.0

- **Exit code** (`c2ff634`): `adk eval` exits `1 if total_failed or not eval_run_summary else 0` — 1 on a failed case, 1 when no case ran, and `NOT_EVALUATED` counts as failed. Measured: a failing case exits 0 on 2.12.0 and 1 on 2.13.0; a passing case exits 0 on both.
- **Duration split** (`e3797a4`): `invocation_duration_v1` results carry `details.duration_details.{total,model,tool,framework}_seconds`, and `--print_detailed_results` prints the breakdown.
- **Vertex rubric verdicts** (`bc220d2`): extra `RubricScore` rows with the ids
  `"explanation"` and `"error"` inside the existing `rubric_scores`.
- **`AgentEvaluator.evaluate`** takes each metric's pass direction from the evaluator's own per-invocation `eval_status` (`5bf7f12`), so lower-is-better custom metrics gate correctly. Judge and user-simulator models stay model-id strings on every 2.x release, resolved through `LLMRegistry`: `BaseLlm` support was added and reverted on main twice (`c12392e` by `cb48b91`, `896be7a76` by `1719d0ed4`), and a `Gemini(...)` instance raises `ValidationError ... Input should be a valid string` (measured on 2.13.0, 2.14.1, 2.16.1 and main; `pytest-agent-evaluator.md` has the registry route).
- **Drive-qualified ids** (`29bb053`): an `eval_set_id` (or app name) starting with a letter and a colon (`c:pass`) is rejected when results are saved — after inference has already been paid for. `validate_evalset.py` flags it (`EVS076`).

See `/adk:eval-analyze` `result-schema.md` for the result-file shapes. **`run_evals.py` stays the recommended command on every version**: it reads the result files, separates failed from never-scored, and gates on `--min-pass-rate`; with `compare_runs.py --max-regressions` and the budget flags it gates on things a single process exit cannot express. Bare `adk eval` on a 2.13+ pin is a `CI001` warning in `lint_workflows.py`, an error on an older or unknown pin.

### In 2.14.0

- **Repeated runs** (`7f3517e`): `adk eval --num_runs N` and `EvalConfig.multi_run_config` (`num_runs`, `cross_run_scoring`, `cross_run_scoring_by_metric`, `cross_run_criteria`, `max_crashed_runs`, `custom_methods`; `/adk:eval-criteria` `criterion-schemas.md`). Results gain `repetition_index`, and pinned session ids are dropped with a warning when `num_runs > 1`. `AgentEvaluator` keeps its own `num_runs` default of 2 and, like `adk web`, ignores `multi_run_config`. `run_evals.py --num-runs N` passes the flag through; `--runs N` repeats the whole call and keeps one result file per run, which `pass_at_k.py` reads.
- **Case parallelism** (`e9e8f6156`): a top-level `"parallelism": N`, `adk eval --parallelism N` and `AgentEvaluator.evaluate(..., parallelism=N)` (also `evaluate_eval_set`); flag or argument > key > default 4. Values below 1 are refused: in the config with `Input should be greater than or equal to 1`, on the command line with `Invalid value for '--parallelism': 0 is not in the range x>=1.` (exit 2). Unrelated to the judge option `parallelism_limit`. `run_evals.py --parallelism N` passes it through.
- **`AgentEvaluator` with a runtime agent** (`ce92e9247`): `agent_module` may be a `BaseNode` or an `App` built in the test instead of a module path (`pytest-agent-evaluator.md`).
- **Eval files outside `agents_dir`** (`ff66b1f17`): `--eval_storage_uri` (on `adk eval`, the `eval_set` sub-commands, `adk web` and `api_server`) accepts `file:///abs/path`; when omitted, `ADK_EVAL_STORAGE_URI` is used, then `agents_dir`. The path must be absolute and local; sets land in `<dir>/<app>/<set>.evalset.json`, results in `<dir>/<app>/.adk/eval_history/`; existing files are not migrated; `adk optimize` honours the variable too. The use case is a read-only agents directory (a container image). On 2.13.0 a `file://` URI stops with `ValueError: Unsupported evals storage URI` before inference, and the variable is silently ignored.
- **`google.adk.tools.tool_args_matcher`** (`ed76f94`, `08c289bb4`): exact, casefold, numeric, contains, ignore and semantic matchers; used by `EnvironmentSimulation` only, so trajectory matching is still exact. Also per-session compaction from a plugin's `before_run_callback` (`9331638`) and prompt-cache creation tokens on `LlmResponse` (`b89dda4`).
- **`adk run --reload_agents`** (`4f8e4aeef`): watches the agent folder for `.py`, `.yaml` and `.yml` changes and reloads the agent, in interactive mode only (needs `watchdog`). 2.13.0 answers `No such option '--reload_agents'`.
- **`adk generate_agent_card [--protocol http] [--host 127.0.0.1] [--port 8000] [--create-file]`** (`875e2aef7`): needs `google-adk[a2a]` and treats the **current directory as the agents directory**, so run it from the parent of your app folders. It prints one card per loadable app in a JSON array, with the RPC URL `{protocol}://{host}:{port}/a2a/{app}`; `--create-file` also writes `<app>/agent.json`; an app that fails to load prints an error and the rest continue. 2.13.0 answers `No such command 'generate_agent_card'`.
- **`adk create` checks the name** (`3655990f6`): `adk create my-agent` exits 2 with `Invalid agent name 'my-agent': must be a valid Python identifier (e.g. 'my_agent', not 'my-agent') and cannot be a Python keyword.` On 2.13.0 it succeeds and `adk run my-agent` then fails with `ValueError: Invalid agent name`. `discover.py` reports such a directory as `ENV015`.
- **A silent turn is recorded** (`94eb6c4fc`): a user turn the agent answers with no event becomes an invocation with no final response, and every case is scored. A trajectory-only metric passes such a case; only a response metric or a rubric catches the silence. Through 2.13.0 the same turn aborts the run (below).
- **Deploy** (`bd77f3f2c`, `e3d0ec926`): `--python_version` on all four `adk deploy` targets (default 3.11; for `agent_engine` the `python_version` in `.agent_engine_config.json` when set, which the flag overrides), and `--extra_packages` pip-installs wheels, sdists and `pyproject.toml` projects.

### New in 2.15.0 (`802db43ab`)

- **pass@k and pass^k criteria** (`5c7a8297e`): `cross_run_criteria` entries with `method: pass_at_k | pass_hat_k` and `k`; without a `threshold` they are informational, printed in the default per-case table (`flaky  FAILED  FPFP  2/4 (50%)  pass@2=0.83  pass^2=0.17`), no `--print_detailed_results` needed; `k` above the effective run count (after `--num_runs`) makes `adk eval` stop with a usage error before inference. 2.14.0 and 2.14.1 refuse them at config load (`CFG078`).
- **Set-level means** (`b64b540c1`): with `cross_run_criteria` configured, each eval set's `Tests passed` / `Tests failed` counts are followed by one indented line per criterion in config order, the mean over the set's cases: `pass_rate: 0.75 (mean over 2 cases)`, `pass^2: 1.00 (mean over 1 of 2 cases)` (a case with no value is left out but counted), `pass_rate: n/a (no case had a value)`. The lines do not depend on the case-by-run table's condition, change neither verdict nor exit code, and are not written to the result file; `summarize_results.py` and `pass_at_k.py` print the same lines on every version. 2.14.1 prints none.
- **Judges ignore thoughts** (`dd7161f7a`) and **simulator and hallucination judges honour `parallelism_limit`** (`656696c4d`): `/adk:eval-criteria` `metric-catalog.md`.
- **Dev-server eval endpoints** answer 500 naming a missing eval manager instead of failing obscurely (`bd4389766`). The Visual Agent Builder routes are gone (`/adk:adk` `environment.md`).

2.15.1 changes nothing in `evaluation/` or `cli/` (`git diff v2.15.0 v2.15.1` is empty there); the
same fixture prints the same table on both. 2.16.0 leaves `adk eval --help` unchanged; in
`evaluation/` it reads capitalised judge labels in `final_response_match_v2` (`CFG080`) and
splits Thai, Lao, Khmer and Myanmar words from digits in `response_match_score`
(`/adk:eval-criteria` `metric-catalog.md`), so either score can move on upgrade.
2.17.0 and 2.17.1 leave `adk eval --help` and `adk --help` byte-identical to 2.16.1, and result
files load both ways between those releases; in `evaluation/` 2.17.0 reads a rubric verdict from
its first word and lets a case seed earlier turns (`session_input.events`, `EVS126`), so judge
scores can move on upgrade too (`metric-catalog.md`).

### Troubleshooting: a traceback and no summary

`adk eval` exits 1 with a traceback, prints no summary and writes no eval history, and the last line reads `ValueError: Inferences should match conversations in eval case. Found 1 inferences and 2 conversations in eval case.` (2.9.2 and 2.13.0, measured; `local_eval_service.py:348` on 2.13.0). One case has a user turn the agent answered with no event at all — an agent that returns without yielding, or a callback that swallows the turn. Inference drops that turn silently, the case then has fewer invocations than conversation turns, and the whole call raises, so the good cases are lost with it. `run_evals.py` recognises the message, prints a hint and exits 2 (the environment could not run the suite). Find the case (`adk run` it, or run the cases one at a time with `run_evals.py --cases`), then either give the agent a fallback reply for that turn or move the turn into its own case. A turn the agent may legitimately leave unanswered does not belong in a multi-turn case below 2.14.0 (`94eb6c4fc`).

## Two other test commands

| Command | What it is |
|---|---|
| `adk test [folder]` | replays recorded interactions from `tests/*.json`. Not `adk eval`. It collects an evalset left loose in `tests/`, finds no `events` key and **skips** it — so the suite reads green while nothing ran |
| `adk conformance record\|test` | records and replays full transcripts to detect drift in requests and tool calls |

## Result files

`<agent_dir>/.adk/eval_history/<app>_<eval_set>_<timestamp>.evalset_result.json`,
written by field name, so snake_case on disk. `adk create` gitignores `.adk/`.

**The timestamp is a raw float**, straight from `time.time()`, so the filename
contains a decimal point:
`app_happy_1730000000.123456.evalset_result.json`. Anything that globs, parses or
sorts these must not assume an integer — and the extra dot means a naive
`name.split(".")[0]` loses the fraction and collides runs made in the same
second. Case management in this plugin sorts on the parsed float.

With `--eval_storage_uri gs://...` the same content goes to Cloud Storage, which
is how CI and humans end up reading the same history (a local `file://` store
needs 2.14.0, above).

## Deploy, briefly

`adk deploy cloud_run --with_cloud_run_sandbox` (present since 2.12.0; only the
docs entry is new) enables the Cloud Run sandbox for code execution, off by
default (`gcloud beta run deploy --sandbox-launcher`). 2.16.0
(`84cb0742b`) adds `adk deploy agent_engine --update_if_exists`: with no
`--agent_engine_id`, it updates the one Agent Runtime with the same display name in
place, fails when several share it, and may not be combined with `--agent_engine_id`;
without it a duplicate display name only warns and a new instance is created. Deployment is outside
this plugin; the evals run against the same agent directory before it ships.

## Neighbours: `agents-cli eval`

Google's Agents CLI wraps a hosted path around the same agents:
`agents-cli eval dataset synthesize` (cases from the user simulator),
`eval generate` (run inference), `eval grade --traces --config` (score traces with
the Agent Platform evaluation service), `eval compare`, `eval analyze`, and
`eval optimize`; `agents-cli eval run` scores trajectories in CI. Its extension
system is **experimental**, so pin the CLI version and commit the extension
lockfile (`agents-cli-extensions.yaml`) and vendored `extensions/` directory. In a
LangChain project, the first-party extension overrides `eval generate`, keeps
`eval grade|compare|analyze` (they read a shared dataset format), and refuses
`eval dataset` and `eval optimize`, which need an ADK agent object. This plugin's
scripts are the local, credential-light equivalent; `/adk:eval-analyze`
`improvement-loop.md` maps one onto the other.

Python is ADK's reference implementation and where its evaluation tooling
lives, so the evals stay in Python even when the production service is written
in Go, Java, TypeScript or Kotlin: `adk eval` or `agents-cli eval run` scores
trajectories against golden datasets in CI and tests the system end to end.

---

Sources: `adk-python: cli/cli_tools_click.py`, `cli/cli_eval.py`, `cli/cli.py`,
`cli/utils/logs.py` (`log_to_tmp_folder`), `cli/agent_test_runner.py`,
`evaluation/eval_config.py`, `evaluation/local_eval_set_results_manager.py`,
`evaluation/_eval_set_results_manager_utils.py` (`create_eval_set_result`),
`cli/utils/evals.py`, `evaluation/local_eval_service.py`, `cli/cli_eval.py` set-level means
(`b64b540c1`, measured at main `13b6ae89c` and on the 2.15.0 wheel),
(`_parallelism_semaphore`, the 2.10 guard), `cli/utils/_eval_storage.py` (2.14.0);
`adk-docs: docs/evaluate/index.md`.
Every flag list above was diffed between the installed 2.9.2, 2.10.0, 2.11.0 and
2.12.0 wheels' `--help` output; `--state_file` is `adk-python` commit `c390266`
(in `v2.12.0`); the bare `adk eval` exit code was measured as 0 on 2.12.0 with a
failing case and as 1 on 2.13.0 (`c2ff634`, in `v2.13.0`); `initial_state.json` is
`3c8c63e`, in `v2.13.0` (`cli/dev_server.py`); every "In 2.14.0" item is an ancestor of tag `v2.14.0`
(`93814c347`), and `adk eval --help`, `adk generate_agent_card --help` and
`adk create my-agent` were run on the 2.14.0 wheel (`file://` and `--parallelism`
refusals measured on 2.13.0; `cli/_cli_generate_agent_card.py`, `cli/cli_create.py`,
`cli/utils/agent_loader.py`, `evaluation/evaluation_generator.py`; the silent-turn
`ValueError` measured on 2.9.2 and 2.13.0); the "New in 2.15.0" items read at main `efc7717bf`, all in tag `v2.15.0` (`802db43ab`); 2.15.1: `git diff v2.15.0 v2.15.1 -- src/google/adk/evaluation src/google/adk/cli` empty, `adk eval` output compared on both wheels; `--update_if_exists`: `cli/cli_tools_click.py` and `cli/cli_deploy.py` at main `bee78e7ce` (`84cb0742b`), in the 2.16.0 `adk deploy agent_engine --help` only; 2.16.0: `adk eval --help` identical to 2.15.1;
`adk-docs: docs/deploy/cloud-run.md` (`cc53b6c14`), `docs/api-reference/cli/` (`2af9bb10d`). Neighbours: "Powering the
Agent Development Lifecycle with any framework, from ADK to LangChain and beyond"
(https://developers.googleblog.com/powering-the-agent-development-lifecycle-with-any-framework-from-adk-to-langchain-and-beyond/),
"One Agent Development Kit, five languages"
(https://cloud.google.com/blog/topics/developers-practitioners/one-agent-development-kit-five-languages),
"Driving the Agent Quality Flywheel from Your Coding Agent"
(https://developers.googleblog.com/driving-the-agent-quality-flywheel-from-your-coding-agent/). 2.17.x: `adk eval --help` and `adk --help` compared on the 2.16.1 and 2.17.1 venvs (identical); `git diff v2.16.1 v2.17.1 -- evaluation/eval_metrics.py evaluation/eval_result.py` empty.
