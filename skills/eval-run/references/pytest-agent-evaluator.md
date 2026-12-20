# The pytest path

`AgentEvaluator` raises an `AssertionError` when a case fails, so pytest's exit
code is a real gate. That is the reason to prefer it over `adk eval` anywhere the
result has to block something.

## The two entry points

```python
await AgentEvaluator.evaluate(
    agent_module="app.agent",            # a module path; from 2.14.0 also a BaseNode or App
    eval_dataset_file_path_or_dir="tests/eval/data",
    num_runs=2,
    agent_name=None,                     # evaluate a named sub-agent
    print_detailed_results=True,
)
```

`evaluate` walks a directory for **`*.test.json`** — only that pattern — and
looks for `test_config.json` **beside each file**. A config under `tests/eval/`
is not found, which is why the template uses the other entry point:

```python
await AgentEvaluator.evaluate_eval_set(
    agent_module="app.agent",
    eval_set=EvalSet.model_validate_json(path.read_text()),
    eval_config=EvalConfig.model_validate(json.loads(config.read_text())),
    num_runs=1,
)
```

Explicit eval set, explicit config, nothing inferred.

## What `num_runs` actually does

It repeats the inference and then **averages each metric across the runs**. So
`num_runs=5` on a case that passes three times and fails twice yields one
averaged score, and whether it passes depends on where the average lands
relative to the threshold.

That is not reliability measurement. It smooths over exactly the variance you
want to see. For reliability, keep `num_runs=1` and run the whole suite several
times with `/adk:eval-run --runs N`, which keeps each run's results separate for
`pass_at_k.py`.

`num_runs` defaults to 2. **On ADK 2.10 and later both entry points validate their inputs
before doing any work; on 2.9.2 they did not:**

| Input | 2.10.0 through 2.12.0 | 2.9.2 |
|---|---|---|
| `num_runs < 1` | `ValueError: \`num_runs\` must be at least 1, got 0.` | accepted, the loop simply ran zero times |
| `evaluate_eval_set` with an empty eval set | `ValueError: No eval cases were evaluated, so there is nothing to report a pass or a failure for.` | passed silently, reporting nothing |
| `evaluate` on a directory with no `*.test.json` | `ValueError: No \`*.test.json\` eval files found in <dir>, so there is nothing to evaluate.` | passed silently |

That last pair is the one worth knowing: on 2.9 a suite that had quietly stopped
finding its cases was a **green** test. On 2.10+ the same suite fails loudly, which
is what you want — a test that evaluates nothing has proved nothing.

**2.13.0 changes how a verdict is read.** The overall per-metric verdict no longer
hard-codes `score >= threshold`: it reads the direction from the evaluator's own
per-invocation `eval_status` values (`5bf7f12`), so a lower-is-better custom
metric (a cost, a latency) passes when it should; when the invocations disagree
it falls back to `>=`.

**A judge or simulator model is a model-id string**, on every 2.x release:
`JudgeModelOptions.judge_model` and the simulator's `model` are typed `str`, and a
`Gemini(...)` instance raises `ValidationError ... Input should be a valid string`
(measured on 2.13.0, 2.14.1, 2.16.1, 2.17.1 and main). `BaseLlm` support was added and
reverted on main twice (`c12392e` by `cb48b91`, `896be7a76` by `1719d0ed4`). To
point the judge at a fake or wrapped model, register its class and name an id it
matches; ADK builds it with `LLMRegistry.new_llm`:

```python
from google.adk.evaluation.eval_metrics import JudgeModelOptions
from google.adk.models import BaseLlm, LLMRegistry

class FakeJudge(BaseLlm):
    @classmethod
    def supported_models(cls) -> list[str]:
        return [r"fake-judge.*"]

    async def generate_content_async(self, llm_request, stream=False):
        raise NotImplementedError  # yield canned LlmResponse objects here

LLMRegistry.register(FakeJudge)
options = JudgeModelOptions(judge_model="fake-judge-1", num_samples=1)
```

### In 2.14.0

**`multi_run_config` is not for this path.** 2.14.0 adds `EvalConfig.multi_run_config`
and `adk eval --num_runs` (`7f3517e`), but `AgentEvaluator` ignores the block
(the docs: "ignore these keys for now") and keeps its own `num_runs` argument
with its default of 2, which averages each metric across runs. For pass@k from
pytest, loop over single runs yourself, or batch with `run_evals.py --runs` and
`pass_at_k.py`. The tool argument matcher (`google.adk.tools.tool_args_matcher`)
is used by `EnvironmentSimulation` only, not by any evaluator.

**An agent built at runtime** (`ce92e9247`): `evaluate` and `evaluate_eval_set`
accept an agent object (any `BaseNode`, a `Workflow`) or an `App` through the same
`agent_module` parameter — there is no `agent=` keyword. An `App` contributes its
`root_agent` plus its plugins, cache and resumability config; selecting a
sub-agent by `agent_name` needs a `BaseAgent` root (else a `TypeError`). Through
2.13.0 the parameter takes only a module path: an object fails with
`ModuleNotFoundError` (its repr is imported as a module name), and `agent=` with
`TypeError: ... unexpected keyword argument 'agent'` (measured).

**`parallelism=`** (`e9e8f6156`): `evaluate` and `evaluate_eval_set` take
`parallelism=N`, which caps how many eval cases run at once and overrides a
top-level `"parallelism"` key in the test config; with neither, the service
default of 4 applies. A value below 1 raises ``ValueError: `parallelism` must be
at least 1, got 0.`` before anything runs. Through 2.13.0 the argument does not
exist and the config key is dropped silently (measured on 2.9.2 and 2.13.0), so
cases run 4 at a time; `validate_config.py` warns about the key as `CFG077`.

**A silent turn no longer sinks the test** (`94eb6c4fc`): from 2.14.0 a user turn the agent answers with no event becomes an
invocation with no final response and every case is scored; a trajectory-only
metric passes it, so keep a response metric in the config. Through 2.13.0 the
turn is dropped at inference and `evaluate` / `evaluate_eval_set` raise
`ValueError: Inferences should match conversations in eval case. Found 1
inferences and 2 conversations in eval case.` — no case is reported, the good
ones included (measured on 2.9.2 and 2.13.0). `LocalEvalService.evaluate`, used
directly, yields the cases that finished before the failing one and then raises.
Give the agent a fallback reply for that turn, or split the turn into its own
case.

## A working test module

```python
EVAL_DIR = pathlib.Path(__file__).parent
EVALSETS = sorted(EVAL_DIR.glob("evalsets/*.evalset.json"))
NUM_RUNS = int(os.getenv("ADK_EVAL_NUM_RUNS", "1"))

@pytest.mark.asyncio
@pytest.mark.parametrize("evalset_path", EVALSETS, ids=lambda p: p.stem)
async def test_evalset(evalset_path):
    eval_set = EvalSet.model_validate_json(evalset_path.read_text())
    eval_config = EvalConfig.model_validate(json.loads(CONFIG.read_text()))
    await AgentEvaluator.evaluate_eval_set(
        agent_module="app.agent", eval_set=eval_set,
        eval_config=eval_config, num_runs=NUM_RUNS, print_detailed_results=True,
    )
```

Parametrizing over files means a failure names the evalset. `/adk:agent-create`
generates this.

## Requirements

- `pip install "google-adk[eval]==2.17.*" pytest pytest-asyncio` — the extra
  pins `google-cloud-aiplatform[evaluation]>=2.2,<3` on 2.12.0 through 2.17.1 (the
  `[eval]` extra is unchanged between them; `>=1.148,<2` on
  2.11.0, no upper bound on 2.9.2); there is no separate `agentplatform`
  package to add. See `/adk:eval-criteria`'s `vertex-requirements.md`
- `tabulate>=0.10` where a 0.9.x pin or lock could linger (`ENV016`, above); the
  recipes scaffold's `pyproject.toml` pins it
- `asyncio_mode = "auto"` in the pytest config, or `@pytest.mark.asyncio` on each
  test
- the agent module importable from the working directory — run pytest from the
  project root
- `.env` loaded: ADK loads it for the agent, but a test process may need
  `dotenv.load_dotenv()` first
- under `-W error::DeprecationWarning`, an exemption for ADK's own warning:
  through 2.16.1 every run on a bare agent (no `App`) emits `The plugins argument
  is deprecated` from inside `AgentEvaluator`, which that flag turns into a
  failure; 2.17.0 (`92eb09709`) stops it

## Behavioural tests beside it

`AgentEvaluator` scores whole evalset cases. For one discrete behaviour (called
the validator, did not call the payment tool, asked before guessing), a plain
pytest assertion over a recorded turn is faster and less brittle:
`gen_test_eval.py --behavioral` writes `tests/eval/test_behaviors.py`, and
`run_pytest_eval.py --behavioral` runs it with `ADK_EVAL_RUNS` repeats and an
optional `ADK_EVAL_MIN_PASS_RATE` floor. Walkthrough:
`/adk:eval-create` `behavioral-tests.md`.

## Reading a failure

`AgentEvaluator` reports each metric that missed its threshold, with the score.
A `NOT_EVALUATED` metric is reported with wording that says it is **not a score
regression** — it still fails the test, but the fix is configuration, not the
agent.

For divergence points and quadrant diagnosis, read the result files with
`/adk:eval-analyze` rather than the pytest output.

**A `TypeError` after scoring is the detail table, not the agent (`ENV016`).**
`print_detailed_results=True` is the default of both entry points. Through
2.15.1, `_print_details` calls tabulate with `maxcolwidths=25`, and tabulate
older than 0.10 raises `TypeError: NoneType takes no arguments` on a column whose
every cell is `None`. From 2.10.0 the four always-on efficiency metrics have no
threshold, so on 2.10.0-2.15.1 **every** run with tabulate <0.10 hits it, a
passing suite included (on 2.9.x only a metric unscored in every invocation
does). The real `AssertionError`, later cases' tables and the `output_file` CSV
are lost. tabulate 0.10.0 (2026-03-04, what a fresh install resolves) never
raises; 2.16.0 (`0cbbe7ca4`) renders empty cells instead.
Fix: `tabulate>=0.10` in the runner's environment, ADK 2.16.0, or
`print_detailed_results=False`. `run_pytest_eval.py` and discovery warn about it,
`check_env.py` notes it, and the generated templates pin `tabulate>=0.10`;
`adk eval` is unaffected (its detail output has been plain text since 2.12.0).

## Old-format data

`evaluate` also accepts the legacy list format with a deprecation warning, and
there is a one-shot converter, `AgentEvaluator.migrate_eval_data_to_new_schema`.
`/adk:eval-create`'s `migrate_legacy.py` does the same with stable ids.

---

Sources: `adk-python: evaluation/agent_evaluator.py` (the `num_runs`, empty
eval-set and no-test-file `ValueError`s, at lines 171, 179 and 363 of the 2.10.0
wheel, 172, 180 and 364 of the 2.11.0 one, 172, 181 and 365 of the 2.12.0 one,
and absent from 2.9.2),
`evaluation/eval_config.py`,
`evaluation/eval_set.py`; `adk-recipes: contrib/python/llm-auditor/eval/`.
Compared across installed 2.9.2, 2.10.0, 2.11.0 and 2.12.0 wheels; the `[eval]`
pins read from each wheel's `METADATA` (2.13.0's compared with 2.12.0's). The
2.13.0 change is commit `5bf7f12`, in `v2.13.0` (`c12392e` and its revert
`cb48b91` cancel out, as do `896be7a76` and `1719d0ed4`, both in 2.17.0;
`JudgeModelOptions` and `LlmBackedUserSimulatorConfig` given a `Gemini` instance
measured on 2.13.0, 2.14.1, 2.16.1 and main `328df69ee`, the type still `str` on
2.17.1; the registry route run on 2.16.1);
multi-run (`7f3517e`), the matcher (`ed76f94`), the runtime-agent signature
(`ce92e9247`), `parallelism=` (`e9e8f6156`) and the silent turn (`94eb6c4fc`) are
in 2.14.0 (tag `93814c347`; the `AgentEvaluator.evaluate` signature read on the
2.14.0 wheel: `agent_module: Union[str, BaseNode, App]`, `parallelism: int | None`,
`num_runs: int = 2`); "ignore these keys for now" is
`adk-python: docs/guides/evaluation/eval_config/index.md` at `efc7717bf`. The
silent-turn failure is `evaluation/local_eval_service.py:348` (2.13.0). The
detail-table `TypeError`: `_print_details` (`maxcolwidths=25`, `4284c6190`, every
2.x tag), efficiency metrics `2d428ead3` (v2.10.0), plain-text `adk eval` details
`69c58ea73` (v2.12.0), the fix `0cbbe7ca4` in tag `v2.16.0` (`90c839560`; probed as fixed on the 2.16.0 wheel);
reproduced on 2.9.2 and 2.11.0-2.15.1 with tabulate 0.9.0 and 0.10.0. The `plugins` warning: `evaluation/evaluation_generator.py` on 2.16.1 (one `DeprecationWarning` from `AgentEvaluator.evaluate_eval_set`, measured) and main `328df69ee` (`92eb09709`, none; in tag `v2.17.0`); its effect under `-W error` inferred, not run.
