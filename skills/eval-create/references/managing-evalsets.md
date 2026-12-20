# Managing an evalset that already exists

Authoring cases is the easy half. The half that decides whether a suite is still
trusted a year later is maintenance: keeping ids meaningful, keeping one concern
per case, not paying twice for the same assertion, and keeping the suite aligned
with an agent that keeps moving. This page covers the three routes that do that
work — the dev UI, the `adk eval_set` CLI, and this plugin's `manage_cases.py` —
and when each is the right one.

## Which route for which job

| Job | Route |
|---|---|
| turn a conversation you just had into a case | dev UI, "Add current session" |
| tweak an agent response inside a saved case | dev UI, "Edit current eval case" |
| create an empty set, or add scenario cases in bulk | `adk eval_set create` / `add_eval_case` |
| generate scenarios from a description | `adk eval_set generate_eval_cases` (see `/adk:eval-simulation`) |
| rename, move, split, dedupe, rebase app names | `manage_cases.py` |
| share history between CI and humans | `--eval_storage_uri gs://<bucket>` (`file://` and `ADK_EVAL_STORAGE_URI` from 2.14.0) |

The dev UI is for *capture and inspection*; the CLI is for *bulk creation*;
`manage_cases.py` is for *refactoring*, which is the operation neither of the
other two offers.

## The dev-server Eval tab

```bash
adk web <agents-dir>
```

1. Pick the agent and have the conversation you want to pin.
2. Open the **Eval** tab on the right.
3. Create a new eval set, or select one that exists.
4. **Add current session** saves the whole conversation as one case.
5. Click a case id to inspect it. The pencil icon (**Edit current eval case**)
   lets you modify agent text responses, delete individual agent messages, or
   delete the case.
6. **Run Evaluation** opens a metric dialog with sliders for
   `tool_trajectory_avg_score` and `response_match_score`, and records the
   thresholds it used alongside the run.

Two cautions, both of which follow from what the UI is for:

- **The sliders are not your config.** They set thresholds for that one
  interactive run. The file CI reads is still `eval_config.json` /
  `test_config.json`; a threshold agreed in the UI has to be written into it by
  hand or with `/adk:eval-criteria`.
- **"Add current session" captures what happened, not what should happen.** If
  the run you just had contains a mistake, the case now specifies the mistake.
  Read the trajectory before you keep it — the same rule as any golden trace.
  Through 2.16.1 a trailing state-only update adds a turn with no user text, and
  rewound turns are kept (2.17.0, `87bf5921c`, skips both); `EVS023`
  flags the empty turn.

A UI run's results land where a CLI run's do: `<agent>/.adk/eval_history/`.

Two 2.10 improvements to editing through the UI or the API. **An edited case keeps
its position** (through 2.9 it was removed and appended, reordering the file). And
the UI's transcript indices (`invocationIndex`, `toolUseIndex`) are **dropped on
save** instead of rejected (`InvocationEvent` became `extra="ignore"`; `Invocation`
still refuses unknown keys).

## The `adk eval_set` CLI

Three subcommands, all taking the agent directory and an eval set id:

```bash
adk eval_set create <agent-dir> <eval_set_id>

adk eval_set add_eval_case <agent-dir> <eval_set_id> \
    --scenarios_file scenarios.json \
    --session_input_file session_input.json

adk eval_set generate_eval_cases <agent-dir> <eval_set_id> \
    --user_simulation_config_file generation_config.json
```

Details that bite:

- `add_eval_case` today only adds **scenario** cases — the `--scenarios_file`
  holds a serialized `ConversationScenarios`, and `--session_input_file` is
  **required**, not optional. Static conversation cases come from capture
  (`session_to_evalset.py`) or from `gen_cases.py`.
- Cases are keyed by a generated id, and an id that already exists is **skipped**
  rather than replaced. That is the same rule this plugin applies everywhere: an
  existing case is a specification.
- All three accept `--eval_storage_uri`, so a set can be created straight into a
  bucket rather than into the working tree.
- `adk eval` accepts either file paths **or** eval set ids managed by ADK, but
  not both in one command.

## Refactoring with `manage_cases.py`

Every mutator shows a write plan first, accepts `--dry-run`, re-validates the
result, and refuses to write over an `eval_id` that already exists.

| Situation | Command |
|---|---|
| an id says nothing about the behaviour | `rename <id> <better_id>` |
| a case sits in the wrong tier file | `move <id> --to <evalset>` |
| a case proves two things at once | `split <id>` |
| the same request was pasted twice | `dedupe [--apply]` |
| the agent directory was renamed | `rebase-app-name <name>` |
| a case is obsolete | `remove <id>` |

`split` cuts a multi-turn case into `<id>_turn_1..N`, one invocation each, and
copies `session_input` and any per-case rubrics onto every part: right for a case
that bundled unrelated requests, **wrong** for a context-retention test, where
turn 3 means something only because turn 1 happened. Read the turns first, and
keep memory cases whole.

`dedupe` matches on the user text plus the expected tool calls and their
arguments. Two cases that match on both cost twice and prove once. Two cases
with the same text but different expected arguments are not duplicates, and it
will not touch them.

**Frozen suites.** A suite marked `"frozen": true` in `eval_registry.json` is a
golden baseline: `remove`, `rename`, `move`, `split`, `dedupe` and `rebase-app-name`
refuse its cases with `EVS120` (exit 2) unless you pass `--unfreeze`; adding cases
is allowed. Deleting the cases a change keeps failing is the quickest way to a
green suite and a worse agent (`/adk:eval-ci` `merge-gates.md`).

None of the mutators will open a legacy list-format file. The conversion loses
enough (ADK assigns a random eval set id on read) that it is its own decision:
run `migrate_legacy.py` first.

## Shared history with GCS

`--eval_storage_uri gs://<bucket>/<prefix>` is accepted by `adk web`, `adk eval`
and every `adk eval_set` subcommand. With it, both the eval **sets** and the
**results** move out of the working tree and into the bucket
(`GcsEvalSetsManager`, `GcsEvalSetResultsManager`), which is what makes a
nightly CI run and a person at a laptop share one history instead of two.
Through 2.13.0 only `gs://` is accepted; 2.14.0 also takes
`file:///abs/path` and reads `ADK_EVAL_STORAGE_URI` when the flag is omitted
(`/adk:eval-run` `gcs-and-live.md`), without migrating existing files.

Use it when the suite is the team's, not one engineer's. Keep the evalset files
in the repository as well when the suite is small: a file under version control
is diffable, reviewable in a pull request, and impossible to lose to a bucket
lifecycle rule. The two are not exclusive — the repository holds the
specification, the bucket holds the run history.

**Your own results manager needs a fourth argument.** An `EvalSetResultsManager` subclass passed to `AgentEvaluator.evaluate_eval_set(eval_set_results_manager=...)` whose `save_eval_set_result` takes only `app_name, eval_set_id, eval_case_results` fails on 2.15.0 to 2.16.1 with `TypeError: ... got an unexpected keyword argument 'multi_run_case_summaries'`, after every case was scored, as soon as a case runs more than once (`AgentEvaluator` repeats twice by default) or the config has a `multi_run_config`. Add `multi_run_case_summaries=None` and store it (`AGT094`, an error on 2.15.0 to 2.16.1, finds the class in any Python file of the project, `tests/` included); 2.17.0 (`0d3e18583`) checks the signature first and leaves the summaries out, so the class works there. `adk eval` uses the built-in managers and is not affected.

## `EVAL.yaml`: the recipes' plugin-skill format

Skills under `adk-recipes/plugins/<plugin>/skills/<skill>/` carry an `EVAL.yaml`
instead of an evalset. It is not an ADK format and `adk eval` cannot read it.
Its shape, as used by `plugins/retail` at `05811bba`:

```yaml
cases:
- id: headphones_under_200
  prompt: "I'm looking for wireless headphones under $200, what do you have?"
  metadata:
    skill_name: retail-product-search
    products: [Vector Search, BigQuery]
  rubric:
    - "The response MUST only include products priced under $200."
    - "The response SHOULD use semantic search to match the user intent."
  assertions:
    - {type: tool_called, tool: retrieve_docs}
    - {type: price_under, value: 200}
```

- One top-level key, `cases`. Each case has `id`, `prompt`, `metadata`
  (`skill_name`, `products`), `rubric` (a list of sentences phrased with MUST,
  MUST NOT and SHOULD, for an LLM judge) and optionally `assertions`.
- Assertion types in use: `contains_product {field, value}`, `price_under
  {value}`, `tool_called {tool}`, `no_hallucination {forbidden}`,
  `mentions_price {value}`, `mentions_field {field}`, `response_not_empty`,
  `response_min_length {value}`, `graceful_no_results`, `skill_covers {topic}`;
  the recipes' scorer also accepts `regex_match`, `json_valid` and `status_code`.
- **A static scorer, not a runner** (`9472726a7`). CI's `tools/run_plugin_eval.py` never calls the skill or a model: it counts rubric lines carrying MUST, SHOULD, SHALL or CANNOT (any case, 15+ characters) and assertions of those 13 types, and fails a file below its optional top-level `threshold` (default and floor 0.80). `tools/validate_plugin_scaffolding.py` checks the plugin layout (`plugin.json`, per-skill `SKILL.md`, `EVAL.yaml`, `README.md`, `.env.example`, `pyproject.toml`, `uv.lock`, `Makefile`, setup and cleanup scripts). Neither shows whether the skill behaves.

`/adk:eval-review`'s `validate_eval_yaml.py` checks this shape (findings
`EVY001`–`EVY012`: parse errors, missing `cases`, `id` or `prompt`, duplicate ids, empty rubrics, rubric lines without a modal word or under 15 characters, unknown assertion types or missing fields, a `tool_called` the `SKILL.md` never mentions, and a `threshold` outside (0, 1] or below 0.80) and never runs the cases. If you want the same
behaviours gated in an ADK project, translate each case: `prompt` becomes the
user turn, `tool_called` an expected tool use, the MUST sentences per-case
rubrics, and the threshold a decision you write into `eval_config.json`.

## Expected calls a release scores 0.0

Two shapes pass on 2.15.0 and later but fail `tool_trajectory_avg_score` on
every release through 2.14.1 (measured on 2.14.1):

- **A call with no arguments: always write `"args": {}`.** An expected call
  written `{"name": "get_current_time"}` loads with `args = None`, which through
  2.14.1 is not equal to the `{}` an actual call can carry (the OpenAI and
  Interactions integrations record `{}`): 0.0 under every match type. 2.15.0 (`6e448cf59`) treats the
  two as equal. `EVS123` flags the missing key; adding it is safe everywhere.
- **A confirmation-gated tool** (`require_confirmation=True`, or a tool calling
  `tool_context.request_confirmation`). Through 2.14.1 the run records the
  framework call `adk_request_confirmation` right after the gated call, so an
  expectation that lists only the gated call scores 0.0 under EXACT (the
  default) and `tool_call_count_v1` counts both. Either use IN_ORDER or
  ANY_ORDER, which tolerate the extra call, or, to keep EXACT on 2.14.x,
  copy the recorded `adk_request_confirmation` call (name and `args`, with its
  `originalFunctionCall` and `toolConfirmation`) from a run into the
  expectation right after the gated call. 2.15.0 (`825a3747e`) drops
  `adk_request_confirmation` and `adk_request_credential` from both sides, so
  that listed entry is ignored there, not unmatched (`EVS124`).
- **A tool gated by a classifier** on its arguments (`/adk:agent-create`
  `app-and-plugins.md`) needs three cases, each with its own trajectory: a
  harmless call that runs unasked, a risky call that must ask (or be blocked),
  and a call made while the classifier is down (a stub `BaseClassifier` whose
  `classify` raises), which must ask too. On 2.14.x the caveat above applies to
  the asking cases only.

## Versioning an evalset with its agent

An evalset is a specification of the agent it was written against, so the two
version together:

- **Commit them in the same change.** A tool rename plus the case updates that
  follow it belong in one commit, with the reason in the message. Reviewers can
  then see that the specification moved deliberately.
- **Never edit a case to make a run pass.** Understand why the behaviour changed
  first. If the new behaviour is correct, change the case and say so; if it is
  not, the case just did its job.
- **Split files by tier, not by topic.** The useful boundary is what a change
  can afford to run: a cheap deterministic set that gates every pull request,
  and a judged set that runs nightly. Topic-shaped files (`claims.evalset.json`,
  `refunds.evalset.json`) look tidy and give CI no way to pick a cheap subset.
- **Keep regression cases forever.** They are the only cases whose value is
  entirely historical, and they are the first ones people delete when a file
  gets long.

Sources: `adk-docs/docs/evaluate/index.md` (Eval tab flow, "Add current
session", "Edit current eval case", the metric dialog, `adk eval` arguments);
`adk-python/src/google/adk/cli/cli_tools_click.py` (`eval_set create`,
`add_eval_case`, `generate_eval_cases` signatures and `--eval_storage_uri`);
`adk-python/src/google/adk/evaluation/local_eval_sets_manager.py` (id rules and
the skip-on-existing behaviour);
`adk-python/src/google/adk/evaluation/_eval_sets_manager_utils.py`
(`update_eval_case_in_eval_set`, in place on 2.10+ and remove-then-append on 2.9);
`adk-python/src/google/adk/evaluation/eval_case.py`
(`InvocationEvent.model_config`, `extra="ignore"` since 2.10); `adk-python/src/google/adk/evaluation/
gcs_eval_sets_manager.py` and `gcs_eval_set_results_manager.py` (GCS storage).
`adk-recipes: plugins/retail/skills/*/EVAL.yaml`,
`docs/recipe-handbook/plugins.md` (`05811bba`); `tools/run_plugin_eval.py` and `tools/validate_plugin_scaffolding.py` read at `9472726a7`; Ippolito and Saadati, "Three
layers, one repo: a tour of google/adk-recipes", Google Developers Blog,
2026-10-15,
https://developers.googleblog.com/three-layers-one-repo-a-tour-of-googleadk-recipes/.
Background reading: the LinkedIn Learning course "Evaluating AI Agents with
Google ADK", which covers the dev-UI evaluation workflow.
No-argument and confirmation calls: `evaluation/trajectory_evaluator.py` and
`evaluation/eval_case.py` (`get_all_tool_calls`), measured on 2.14.1 and main
`287c0b0e6` (`6e448cf59`, `825a3747e`, both in 2.15.0). Results managers: `evaluation/local_eval_service.py` at tags `v2.14.1`, `v2.15.0`, `v2.15.1`, `v2.16.0` and main `edf3caa80` (`0d3e18583`); the `TypeError` measured on 2.16.0 and 2.16.1 with two runs, gone on main and in tag `v2.17.0`. Captured sessions: `evaluation/evaluation_generator.py` (`convert_events_to_eval_invocations`) on 2.16.1 and main `ca937f769` (in tag `v2.17.0`; `87bf5921c`; the empty turn measured). Classifier-gated tools: Yuhan Gao and Patrick Marlow, "Decision models in ADK", Google Cloud Blog, 2026-12-10, https://cloud.google.com/blog/topics/developers-practitioners/decision-models-in-adk/ (paraphrased, no phrase quoted).
