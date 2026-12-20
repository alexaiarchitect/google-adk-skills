# Environment simulation

## What it is

User simulation fakes the person. **Environment simulation fakes the tools**:
mocked responses, injected errors, injected latency, so you can test what the
agent does when a backend fails without arranging for a backend to fail.

It is configured on the **agent** side, not in the eval config, because it changes
what the tools return rather than how results are scored.

Through 2.13.0 the feature is gated `@experimental(FeatureName.ENVIRONMENT_SIMULATION)`
and prints `[EXPERIMENTAL] feature ENVIRONMENT_SIMULATION is enabled.`; 2.14.0 makes
it stable (`799fc9459`, below). The shapes below held from 2.9.2 to 2.12.0.

## Where the classes live

The `google.adk.tools.environment_simulation` package exports **only**
`EnvironmentSimulationFactory`; importing a config class from it raises
`ImportError`. Every config class is one level down:

```python
from google.adk.tools.environment_simulation import EnvironmentSimulationFactory
from google.adk.tools.environment_simulation.environment_simulation_config import (
    EnvironmentSimulationConfig,
    InjectedError,
    InjectionConfig,
    MockStrategy,
    ToolSimulationConfig,
)
```

## Config shape

```python
EnvironmentSimulationConfig(
    simulation_model=os.getenv("MODEL_NAME", "gemini-flash-latest"),
    tool_simulation_configs=[
        ToolSimulationConfig(
            tool_name="check_cost_centre_funds",
            mock_strategy_type=MockStrategy.MOCK_STRATEGY_UNSPECIFIED,
            injection_configs=[
                InjectionConfig(
                    injection_probability=0.0,          # the default is 1.0
                    injected_error=InjectedError(
                        injected_http_error_code=503,
                        error_message="the funds service is temporarily unavailable",
                    ),
                ),
                InjectionConfig(
                    injection_probability=0.0,
                    injected_latency_seconds=5.0,
                    injected_response={"status": "ok", "available_usd": 5000.0},
                ),
            ],
        ),
    ],
)
```

| Field | Where | Notes |
|---|---|---|
| `simulation_model` | config | analyses tools and generates mocks. ADK defaults it to `gemini-2.5-flash`, which this plugin's policy (from `adk-recipes: AGENTS.md`) treats as retiring — set it explicitly. From 2.15.0 a Gemini 4 `simulation_model` left on the default thinking config is sent `thinking_level=MEDIUM` instead of the 10240-token budget (`36ac021eb`); from 2.17.1 so is a `-latest` alias (`8921b94f3`), which through 2.17.0 gets the budget (set `simulation_model_configuration`; `SIM035` reports this for the JSON simulator config only, this Python field is not read) |
| `environment_data` | config | a JSON *string* of domain context (a database snapshot) fed to mock generation |
| `tracing` | config | a JSON *string* of a prior run, for mock generation with history |
| `tool_name` | tool | must match the registered tool name exactly; duplicates are rejected |
| `mock_strategy_type` | tool | what happens when no injection fires (see below) |
| `injection_probability` | injection | **defaults to 1.0**; `0.0` never fires |
| `match_args` | injection | fire only when the call's arguments contain all these pairs |
| `injected_error` | injection | becomes `{"error_code": ..., "error_message": ...}` in the tool response |
| `injected_response` | injection | a fixed result dict |
| `injected_latency_seconds` | injection | `<= 120`; attaches to an error or response entry |
| `random_seed` | injection | seeds the probability draw, so a flaky injection is reproducible |

## `mock_strategy_type` is an integer in JSON

`MockStrategy` is a plain `enum.Enum` with integer values, so a JSON config must
carry the number. The member *name* is rejected: *"Input should be 0, 1 or 2"*.

| Value | Member | Meaning |
|---|---|---|
| `0` | `MOCK_STRATEGY_UNSPECIFIED` | no fallback mock |
| `1` | `MOCK_STRATEGY_TOOL_SPEC` | an LLM invents a response from the tool's schema and a state store the engine keeps (below) |
| `2` | `MOCK_STRATEGY_TRACING` | **deprecated in ADK**; use `TOOL_SPEC` with `tracing=` input instead |

Python code uses the member (`MockStrategy.MOCK_STRATEGY_TOOL_SPEC`); a generated
`.json` uses `1`. Through 2.16.1 the `TOOL_SPEC` state store is one per engine, shared
by every session, case and `num_runs` repetition through the same plugin, so state
a mock invented in one case (an order it "created") is visible to the next;
2.17.0 (`526e379d3`) keeps one per app, user and session. On 2.16.1, rerun a
case alone before trusting a result that may hang on another case's state.

## Constraints ADK enforces

A config that breaks any of these raises at validation, not at run time:

- `tool_simulation_configs` must not be empty, and tool names must be unique.
- Each `InjectionConfig` must set **exactly one** of `injected_error` /
  `injected_response` — *"not both, and not neither"*. A latency-only entry is
  therefore rejected; attach latency to an error or response entry.
- `InjectedError` requires **both** `injected_http_error_code` and
  `error_message`.
- A tool with no `injection_configs` must set a non-`UNSPECIFIED`
  `mock_strategy_type`.
- `injected_latency_seconds <= 120`.

Unknown keys are accepted and ignored, so a misspelled field does nothing.

## What happens on a call

The simulator sits in `before_tool_callback`, so it runs instead of the tool:

1. Tool not in the config → returns `None`, the real tool runs.
2. Injections are checked **in list order**. The first whose `match_args` match
   and whose probability draw passes sleeps for its latency and returns its
   error or response.
3. No injection fired and `mock_strategy_type` is `UNSPECIFIED` → ADK logs
   *"did not hit any injection config and has no mock strategy configured"* and
   returns `None`, so the real tool runs.
4. Otherwise the strategy generates a response with the simulation model.

**Cost note.** If *any* tool has a non-`UNSPECIFIED` strategy, the first simulated
call runs a tool-connection analysis over the whole tool set with
`simulation_model`, and every mocked call after that costs a model call; an
injection-only config costs nothing.

## How it attaches

`EnvironmentSimulationFactory` gives two forms, and nothing about the agent needs
to change:

```python
app = App(name="app", root_agent=root_agent,
          plugins=[EnvironmentSimulationFactory.create_plugin(SIMULATION)])

# or, for one agent only:
root_agent.before_tool_callback = EnvironmentSimulationFactory.create_callback(SIMULATION)
```

`create_plugin` returns an `EnvironmentSimulationPlugin` — a `BasePlugin` whose
`before_tool_callback` calls the engine, so it applies to every agent in the App.
Keep the simulated App separate from the real one so production cannot pick it up.

## Keep injections off unless the case is about them

A suite where a third of tool calls randomly fail is a flaky suite, not a robust
one: every case becomes non-deterministic, and you lose the ability to tell a
regression from bad luck.

Because `injection_probability` defaults to **1.0**, "off" has to be written
down. This plugin's generator writes `0.0` on every entry, and the case that
tests a failure path raises exactly one of them to `1.0`. Where a probability
between the two is genuinely the point, pin `random_seed` so the run is
reproducible. Deterministic failure injection tests error handling; random
failure injection tests your patience.

## What it is good for

- **Error paths.** Does the agent retry, report, or invent a result when a tool
  fails? This is where returning errors rather than raising pays off — and where
  an agent that ignores the error shows itself.
- **Latency.** Does a slow tool cause a timeout, a duplicate call, or a
  user-visible hang?
- **Data you cannot arrange.** A frozen cost centre, a restricted category, a
  record in a state that takes a week to reach in the real system.
- **Adversarial fixtures.** A tool result that is well-formed and should not be
  acted on.

## Alternatives, in order of weight

1. **Fixture data in the tool itself.** Simplest, fully deterministic, and enough
   for most cases. The fixture agents in this plugin do this.
2. **Environment simulation.** Configured rather than coded, and it can inject
   failures a fixture cannot easily express.
3. **A separate agent variant wired to fake tools.** Heaviest; reach for it only
   when the agent's own structure has to differ.

Start at 1 and move up only when you need something it cannot do. For a data agent, generate the fixture data from a frozen description of the business plus a fixed seed, so every run sees identical tables and the expected answers can be recomputed; keep a model only for free text such as documents, since model-generated rows differ between runs (Sharma and Pedapudi; the answer keys and decoys are in `/adk:eval-create` `trap-mocks.md`).

## New in 2.14.0: argument matchers

2.14.0 (`ed76f94`, `08c289bb4`) adds **pluggable argument matching**, including semantic matching,
to injections, so an injection for cost centre `"Marketing EMEA"` also fires
on `"EMEA marketing"` without listing every spelling:

```python
InjectionConfig(
    match_args={"cost_centre": "Marketing EMEA"},
    args_matcher={"per_arg_matchers": {"cost_centre": {"type": "semantic"}}},
    injected_error=InjectedError(injected_http_error_code=503,
                                 error_message="funds service unavailable"),
    injection_probability=1.0)
```

- `args_matcher` is a `ToolArgsMatcher` (`default_matcher`, `per_arg_matchers`,
  `allow_extra_args=True`; built-ins `exact`, `casefold`, `numeric`,
  `contains`, `ignore`, `semantic`) and **requires `match_args`**, else a
  validation error.
- **Exact first**: configs whose `match_args` equal the request are tried, in
  order, before any matcher runs, and an equal value never consults a model.
- The `semantic` matcher asks a model for a verdict, a 0..1 score and a reason
  (`model` defaults to `simulation_model`; optional `criteria`,
  `timeout_seconds` 60); results are cached and the engine bounds concurrent
  comparisons. Each miss costs a model call, so keep it off cases that gate.
- `ENVIRONMENT_SIMULATION` is STABLE in 2.14.0 and its classes lose the warning;
  the matcher itself stays experimental (`TOOL_ARGS_MATCHER`, on by default).
- In 2.14.0 nothing else uses the matcher: `tool_trajectory_avg_score` still
  compares arguments exactly. 2.15.0 also drives a metric with it,
  `tool_parameter_match` (`04ba41209`, `CFG079`; `/adk:eval-criteria`
  `metric-catalog.md`), and sends a Gemini 4 `semantic` matcher
  `thinking_level=LOW` when its thinking config is the default (`fa7b20458`;
  from 2.17.1 also to a `-latest` alias).

On 2.13.0 `InjectionConfig` silently ignores `args_matcher` (exact `match_args` only), and `google.adk.tools.tool_args_matcher` does not import.

## New in 2.15.0: `ctx`, scope and `working_dir` on environments

Not simulation, but it reaches the same projects. `BaseEnvironment` (`google.adk.environment`, the
workspace behind `EnvironmentToolset` and skills) passes the calling `Context` to `initialize`,
`execute`, `read_file`, `read_file_stream` and `write_file` as a keyword-only `*, ctx=None`
(`1bd22e34d`). A subclass whose overrides lack it keeps working on 2.15.0, but defining the class
warns: ``DeprecationWarning: <Class> overrides initialize, read_file, write_file without a `ctx`
keyword argument. Add `*, ctx=None` to the signature; ...``. The toolsets initialise the environment
from each tool call, with that call's context (`61efa3003`), once per `scope` (`691ecbeed`):
`EnvironmentScope.SHARED` (default), `USER` or `SESSION` (`google.adk.environment`; 2.14.1 has none). A `USER` or `SESSION` environment called
without a session raises ``ValueError: <Class> has the <scope> scope, so it can only be initialized
with a context that has a session.``; a close never overlaps an `initialize`, and an `initialize`
exception reaches `on_tool_error_callback` like any tool exception. `working_dir` is no longer
abstract and defaults to `None` (`d05e48203`): E2B, Daytona, OpenSandbox and Agent Engine return
their fixed path before `initialize`, so the model is told the working directory from the first
request; only `LocalEnvironment`, or a custom environment returning `None` (a `RuntimeError` reads as
`None`), leaves it out until a tool call has initialised it. On 2.14.1 `working_dir` is abstract and
`LocalEnvironment().working_dir` raises ``RuntimeError: `working_dir` is not set. Call initialize()
first.``. Add the keyword now; it is harmless there.

## What it does not replace

Simulated tool results are not the real backend. A schema that drifted, an API
that changed its error format, a field that started arriving null — none of that
shows up here. Environment simulation tests the agent's *handling*; integration
tests against the real thing test your assumptions about what it returns.

---

Sources: `adk-python: tools/environment_simulation/` (`environment_simulation_{config,engine,factory,plugin}.py`, `__init__.py`);
`adk-docs: docs/evaluate/environment_simulation.md`; every field compared from the 2.9.2 to the 2.12.0 wheel; the 2.13.0 warning measured; `tool_args_matcher/_semantic_arg_matcher.py` and
`features/_feature_registry.py` read in the 2.14.0 wheel (`ENVIRONMENT_SIMULATION` STABLE, `TOOL_ARGS_MATCHER` EXPERIMENTAL default on; no module under `evaluation/`
imports the matcher). The `gemini-2.5-flash` policy is this plugin's, sourced from `adk-recipes: AGENTS.md`, not from ADK —
ADK still defaults `simulation_model` to it. `environment/_base_environment.py`
and `tools/environment/_environment_toolset.py` read at main `efc7717bf` (`1bd22e34d`); `61efa3003` (`_environment_toolset.py`, `_utils.py`, `skill_toolset.py`) read at main `287c0b0e6`, the warning measured there; `d05e48203` (`working_dir`) and `691ecbeed` (`EnvironmentScope`, `tools/environment/_utils.py`) measured at main `13b6ae89c` and on 2.14.1, re-checked on the 2.15.0 wheel (`802db43ab`); the Gemini 4 thinking levels (`36ac021eb`, `utils/model_name_utils.py`, `environment_simulation_engine.py`; `fa7b20458`, `_semantic_arg_matcher.py`) read at `802db43ab`. Seeded data fixtures: Eva Sharma and Sunil Pedapudi, "Frontier and Center: Why your data agents need a 'wind tunnel'", Google Cloud Blog, 2026-11-21, https://cloud.google.com/blog/products/data-analytics/a-data-simulator-to-test-agents (no ADK content; paraphrased; no figures reproduced). Simulation state: `tools/environment_simulation/environment_simulation_engine.py` (`_state_store`) on 2.16.1 and main `ca937f769` (`526e379d3`, `_state_store_for`, in tag `v2.17.0`), a fake `TOOL_SPEC` strategy over sessions `s1` and `s2` measured on both. Thinking for the `-latest` aliases: `environment_simulation_config.py` and `utils/_model_name_utils.py` at tag `v2.17.1` (`8921b94f3`).
