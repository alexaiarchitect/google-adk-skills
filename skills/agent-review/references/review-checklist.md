# Review rules

Every check `lint_agent.py` performs, with what triggers it and where the rule
comes from. Ids are stable.

## Agent configuration

| Id | Severity | Trigger | Why |
|---|---|---|---|
| `AGT001` | warn | `SequentialAgent`, `ParallelAgent` or `LoopAgent` | superseded by `google.adk.workflow.Workflow`; keep only where an `LlmAgent` must transfer into the block |
| `AGT002` | warn | `global_instruction=` | deprecated; use `GlobalInstructionPlugin` on the `App`, imported from `google.adk.plugins.global_instruction_plugin` |
| `AGT003` | **error** | `generate_content_config` carrying `tools`, `system_instruction`, `response_schema` or `http_options.base_url` (also `httpOptions` / `baseUrl`) | ADK owns these and raises at construction (for the base URL, 2.9.2 through 2.14.1: `Base URL is a transport setting and must be set on the model or its client, not via LlmAgent.generate_content_config.http_options.base_url.`); they belong in `tools=`, `instruction=`, `output_schema=`, and the base URL on the model or its client (e.g. `Gemini(model=..., base_url=...)`) |
| `AGT004` | warn | a hardcoded dated model id | it will be retired |
| `AGT005` | warn | `gemini-2.0-flash` or `gemini-2.5-flash` | retiring. This is the plugin's policy, from `adk-recipes: AGENTS.md` — ADK does not deprecate these ids and still defaults the judge and simulation models to `gemini-2.5-flash`, so it warns rather than errors |
| `AGT006` | warn | a preview or `-exp` model id | withdrawn without notice |
| `AGT007` | info | no `model=` | fine for a sub-agent, which inherits; the root agent should be explicit |
| `AGT011` | **error** | a name that is not a Python identifier, or is `"user"` | rejected by the validator |
| `AGT012` | **error** | an `LlmAgent` with no `name` | required |
| `AGT015` | warn | two agents anywhere in the tree share a `name`: siblings, cousins, or an agent and one of its descendants | ADK only logs a warning (siblings before 2.13; the whole tree from 2.13, "find_agent() returns the first match in a depth-first walk"), but routing and `find_agent` by name become ambiguous |
| `AGT016` | **error** | `temperature`, `top_p`, `max_output_tokens` and friends passed to the agent | raises at construction; move them into `generate_content_config` |
| `AGT084` | info | `generate_content_config` (inline `GenerateContentConfig(...)`, a module constant or a dict) sets an int `max_output_tokens` below 1024 on an agent whose resolved model id is in the plugin's thinking family (`gemini-2.5-*`, `gemini-3*`, `gemini-flash-latest`, `gemini-pro-latest`, `gemini-flash-lite-latest`; Live and TTS ids excluded; an env-only or unknown id is skipped). Exempt when the same config's `thinking_config` sets `thinking_budget=0` or `thinking_level` MINIMAL (LOW is not exempt) | the cap is a ceiling, not a thinking budget: a hard turn spends it on reasoning and stops mid-chain, so the reply is truncated or wrong, while easy turns use the same thinking tokens either way; ADK accepts the value silently. Bound the answer with the instruction or `thinking_config`; keep the cap at 1024 or more, or drop it (`model-policy.md`) |
| `AGT087` | warn / info | `include_thoughts=True`, a `PlanReActPlanner` or a `RemoteA2aAgent` in a project whose eval config uses a judge metric (`final_response_match_v2`, the rubric metrics, `hallucinations_v1`, `per_turn_user_simulator_quality_v1`, `response_evaluation_score`, `safety_v1`). **Warn** on a runner ≤ 2.14.1; info on 2.15.0 and later or unprobed, or when there is no eval config yet | through 2.14.1 those judges read `thought=True` parts as part of the answer, so the reasoning is graded with the reply; 2.15.0 (`dd7161f7a`) skips them. Set `include_thoughts=False` for eval runs, or grade a planner or remote agent with `response_match_score` or the Vertex `multi_turn_*` metrics (`model-policy.md`) |
| `AGT085` | **error** | `max_parallel_workers=` on an `LlmAgent` / `Agent`: any value (even `None`) on a runner ≤ 2.14.1; on 2.15.0 and later or unprobed, a value below 1 or no `parallel_worker=True` (`None` or an unreadable value is left alone). `@node(...)` / `Node(...)` are never flagged | no release through 2.14.1 has the field and `LlmAgent` forbids extra inputs, so 2.14.0 (like 2.13.0) raises `ValidationError ... Extra inputs are not permitted` at construction; 2.15.0 (`5e4f0e18c`) adds it (≥ 1, only with `parallel_worker=True`). On 2.14.x drop the kwarg (an agent worker cannot be throttled; `parallel_worker=True` alone is fine), or cap a function node with `@node(parallel_worker=True, max_parallel_workers=N)` (2.4.0+) |
| `AGT090` | **error** / warn / info | `generate_content_config` (a `GenerateContentConfig` / `AnthropicGenerateContentConfig` call, a dict or a module constant) sets `temperature`, `top_p` or `top_k` to anything but `None` on an `LlmAgent` / `Agent` whose model is Claude through ADK's own adapter: `model="claude-..."` (literal, constant or `os.getenv` default), `Claude(...)` or `AnthropicLlm(...)`; not `LiteLlm(model="anthropic/...")`. **Error** on a runner at 2.15.0 or older; **warn** on 2.15.1, main and unprobed; **info** on every version when the same config turns thinking (a non-zero `thinking_budget`) or `effort` on | through 2.15.0 the fields go to `messages.create` as keywords and anthropic 1.0 and later (a fresh install gets 2.x) raise `TypeError: AsyncMessages.create() got an unexpected keyword argument 'temperature'` on every request; 2.15.1 (`debf43da4`) drops them with a `UserWarning` on Claude API 2026-10-21 and later (the anthropic 2.x default) and sends them in `extra_body` otherwise; with thinking or effort on every version drops them. Remove them and steer with the instruction or `effort`; on 2.15.0 or older upgrade or pin `anthropic<1` (`model-policy.md`) |
| `AGT019` | info | `output_schema` together with `tools` | supported in 2.x, but the model may answer with structured output instead of calling a tool |
| `AGT020` | warn | no `instruction` | behaviour is whatever the model guesses, and nothing is testable |

## Tools

| Id | Severity | Trigger | Why |
|---|---|---|---|
| `AGT040` | **error** | no docstring | the docstring is the entire description the model gets |
| `AGT041` | warn | a docstring under ~40 characters | too thin to disambiguate from a neighbouring tool |
| `AGT042` | warn | no `Args:` section | the model fills arguments from this text |
| `AGT043` | **error** | a parameter with no type annotation | ADK builds the declaration from the hints |
| `AGT044` | warn | `raise` inside a tool | an exception ends the invocation; a returned `{"status": "error"}` is an observation the model can correct from |
| `AGT045` | info | returns something that is not a dict or a string (streaming tools are skipped; see `AGT081`) | a dict gives judges and groundedness checks something to read |
| `AGT046` | info | a returned dict with no `status` key | makes success and failure explicit |
| `AGT047` | warn | `time.sleep`, `requests`, `subprocess` in a sync tool | a sync tool is awaited inline, so a blocking call freezes the whole run |
| `AGT086` | **error** / info | a parameter annotated with a plain `Enum` (or `Optional[...]`, `... \| None`) used as a string: `== "x"`, `in` a string collection, `json.dumps`, a `str` method, a string-keyed lookup, a `match` with string cases. **Error** on 2.14.0, newer or no `--adk-version` (and on 2.13.0 when `.env` sets `ADK_ENABLE_FUNCTION_TOOL_ARG_VALIDATION`), info otherwise. Info on every version for `str()` or an f-string of a non-`StrEnum` | from 2.14.0 the argument arrives as the member (`82fe029`), so `category == "travel"` is always false and `json.dumps` raises `TypeError`; a `(str, Enum)` still compares but renders `Cls.MEMBER`. Compare with the member or `.value`, or use `enum.StrEnum`; a value the model got wrong still arrives as a string (`../../agent-create/references/eval-ready-architecture.md`) |
| `AGT089` | info | `McpInstructionProvider` without `arguments=`: from ADK 2.15.0 the provider no longer fills prompt arguments from `session.state` (`889ddd313`); a prompt that declares arguments gets none, and ADK raises nothing — the MCP server decides. Pass `arguments=` (a mapping, or a callable over `ReadonlyContext`) when the prompt declares any | through 2.14.1 the provider listed the server's prompts and filled each declared argument from state; an agent that relied on that now gets an instruction rendered without them (`/adk:agent-create` `app-and-plugins.md`) |
| `AGT030` | info | a bound tool defined outside the project | its contract could not be read statically |

## State, app and structure

| Id | Severity | Trigger | Why |
|---|---|---|---|
| `AGT013` | **error** | `session.state[...] = ...` on a service-fetched session | not recorded as an event, so not persisted and not replayed |
| `AGT080` | warn | a `{key}` placeholder in a string `instruction` that nothing writes — no `output_key`, `tool_context.state[...]`, `callback_context.state[...]` or `state_delta` in the agent directory — and no evalset seeds in `session_input.state`; skipped when a write uses a computed key, and for `{artifact.…}` and `{key?}` | building the instruction raises `KeyError: Context variable not found`, so the first turn fails. Write it in a `before_agent_callback`, from a tool or `output_key`, seed it, or make it optional with `{key?}` |
| `AGT014` | info | no `App` exported | the loader prefers one, and plugins, caching and resumability only reach a run through it |
| `AGT050` | warn | a `root_agent.yaml` config agent | the config classes are deprecated in 2.x; 2.13 made the `AGENT_CONFIG` flag stable, through 2.13.0 the loader also warns `[EXPERIMENTAL]` (gone in 2.14.0), and on every version the classes stay `@deprecated` (`LlmAgentConfig is deprecated`, which no `ADK_SUPPRESS_*` silences) |
| `AGT051` | **error** | nothing loadable exported | `AgentLoader` looks for `app`, then `root_agent`; `adk eval` and `AgentEvaluator` additionally accept `get_agent_async`, so a factory-only module evaluates but will not load in `adk web` / `adk run` |
| `AGT091` | **error** / info | `retry_config` assigned to a built `Workflow`: `wf.retry_config = ...` or `setattr(wf, "retry_config", ...)` on a name bound to `Workflow(...)` or a subclass, or `self.retry_config = ...` inside a `Workflow` subclass (`model_post_init` named). Error on 2.16.0+, `main` and unprobed; info on 2.15.1 or older | 2.16.0 (`f04b5fe42`) freezes the field: `ValidationError ... Field is frozen [type=frozen_field]`, at construction when set in `model_post_init`, so the agent never loads. Pass it to `Workflow(...)`, or use `node(wf, retry_config=...)` / `wf.model_copy(update=...)`; a child's own `retry_config` replaces the workflow's for that child (`/adk:agent-create` `workflow-graphs.md`) |
| `AGT092` | warn / info | a literal `plugins=[...]` (`App`, `Runner`, `InMemoryRunner`) where `MultimodalToolResultsPlugin` comes before a plugin that defines `after_tool_callback`, or is used while an agent in the package sets its own (info when the only later plugins are classes that cannot be read); `SaveFilesAsArtifactsPlugin` before a plugin that defines `on_user_message_callback`, unless the runner certainly has an artifact service (info). Through 2.16.1 and unprobed; silent from 2.16.2 and on `main` | the plugin returns its input instead of None, and the first value that is not None ends the chain: the later callbacks, and for tool results the agent's own, are skipped without an error. Fixed by `372c89a1a` (main after 2.16.1; reproduced on 2.16.1). List the plugin last; the agent's own `after_tool_callback` stays skipped even then, so move that logic into a plugin listed before it |
| `AGT093` | warn / info | `Workflow(graph=...)` or `wf.model_copy(update={"graph": ...})` on a `Workflow` or subclass, without `validate_graph()`. Through 2.16.1 and unprobed: warn when it is nested in another workflow or called through `ctx.run_node`, info otherwise. Info from 2.16.2 and on `main`. Never `graph=None` or another workflow's `.graph` | through 2.16.1 the graph is not validated and its terminal nodes are not computed, so the nested workflow hands on None instead of its output. `2fbd38dfb` (main after 2.16.1) validates it when the workflow is built, and several terminal nodes with output then fail at run time without a `JoinNode`. Use `edges=`, or call `graph.validate_graph()` first |
| `AGT094` | **error** / info | a subclass of `EvalSetResultsManager` (or the local / GCS one) whose `save_eval_set_result` takes neither `multi_run_case_summaries` nor `**kwargs`, in any Python file of the project, `tests/` included. Error on 2.15.0-2.16.1 and unprobed; info from 2.16.2 and on `main`; nothing before 2.15.0 | a multi-run eval (`AgentEvaluator` runs each case twice by default) passes that keyword: `TypeError` after the last run, with nothing saved. `0d3e18583` (main after 2.16.1) leaves it out, so the results are saved and the summaries dropped. Add `multi_run_case_summaries=None` and store it |
| `AGT095` | warn / **error** | `node(X, auth_config=...)` or `build_node(X, auth_config=...)` (ADK's workflow API) where `X` is already a node or a tool: a `FunctionNode(...)`, an `@node` function, an `LlmAgent` / `Agent` (or subclass), `node(...)` of one of those, or a tool instance (`FunctionTool(...)`, `AgentTool(...)`, any ADK `...Tool` or subclass). **Warn** through 2.16.1 and unprobed; **error** from 2.16.2 and on `main`, except a FunctionNode that reruns on resume (silent). Never a plain function, `@node(auth_config=...)` itself, a node with its own `auth_config`, or anything unresolved | through 2.16.1 `build_node` hands `auth_config` only to a plain function it wraps itself, so here the config is dropped without an error and the node runs without asking for credentials (measured on 2.16.1). `137176d22` (main after 2.16.1) keeps it on a FunctionNode with `rerun_on_resume=True` and raises `WorkflowConfigurationError` for the rest. Put the config where the function becomes a node: `@node(auth_config=..., rerun_on_resume=True)`, `FunctionNode(func=..., auth_config=..., rerun_on_resume=True)` or `node(<plain function>, ...)` |
| `AGT096` | **error** | `OpenAIDecisionsClassifier` or `TypesafeClassifier` imported from `google.adk.labs.classifiers`, or read as an attribute of that module. Every version | that module has never exported them: `ImportError` (or `AttributeError`), so the agent does not load (measured on 2.13.0, 2.14.1, 2.16.1 and main). Import them from `google.adk.integrations.openai` (from 2.14.0) and `google.adk.integrations.typesafe` (from 2.13.0) |
| `AGT097` | **error** / warn | `ClassifierNode(questions=, route_question=, route_fn=, routes=)` or `GeminiDecisionsClassifier(vertexai=, project=, location=, credentials=, api_version=)`, arguments that exist only on main after 2.16.1. Through 2.16.1 and unprobed: **error** for `questions=` etc. without `question=`; **warn** with `question=` (or `**kwargs`) and for the classifier's arguments. From 2.16.2 and on `main`: **error** only for those `ClassifierNode` arguments next to `question=`; silent otherwise | 2.13.0-2.16.1 ignore keyword arguments these classes do not know: without `question=` the node raises `question Field required`, with it the node asks that one question and drops the rest, and the classifier still calls the Gemini Developer API with an API key, not Vertex AI. Main (`2b46f6625`, `72988bf4b`) adds them but raises for `questions` / `route_question` / `route_fn` / `routes` next to `question=`. Through 2.16.1 ask one question per node and pass `api_key=` |
| `AGT098` | info | (heuristic) a project function passed as `require_confirmation=` whose `except` handler returns False / None / 0 / "" or falls off the end of the function; a `before_tool_callback` (an agent's, or a `BasePlugin` subclass's method) whose `try` returns a value to block the call while its `except` handler returns None or falls off the end. Every version. Never a handler that raises, a callback whose `try` only logs, or a method reference | the gate fails open: when the check itself fails (a lookup error), ADK asks for no confirmation, or the callback lets the tool run as if it had passed. Return True from the predicate's handler, or the blocking response from the callback's, or re-raise |
| `AGT000` | **error** | the file could not be parsed | |

## Live agents (`AGT081`)

| Id | Severity | Trigger | Why |
|---|---|---|---|
| `AGT081` | warn / info | a streaming tool (an `async def` whose body `yield`s, or annotated `AsyncGenerator`/`AsyncIterator`) bound to an `LlmAgent`. **Warn** when the model is a text model; **info** when it is live (`gemini-3.8-live`, a `-live-` or `native-audio` id, `CascadeLive(...)`; a sub-agent inherits its parent's) and no eval config beside the agent sets `live_model_config` | ADK marks async-generator tools `NON_BLOCKING` only under `run_live`. Through `run_async` (`adk run`, `adk eval` without `live_model_config`, text `adk web`) a second `yield` aborts the run on 2.12+ (`ValueError: Output already set`) and on 2.9.2 the body never runs. Fix a text agent with a plain return-once tool; give a live agent's evals `"live_model_config": {}` and bind `stop_streaming` (`/adk:agent-create` `live-agents.md`) |

## Context caching

When each is worth acting on, and how to prove a caching change paid:
`../../agent-create/references/context-caching.md`.

| Id | Severity | Trigger | Why |
|---|---|---|---|
| `AGT060` | warn | `static_instruction` built with an f-string, `.format()`, `%`, a `datetime`/`date`/`time`/`uuid`/`random`/`secrets` call, a `{var}` placeholder, or an `InstructionProvider` / lambda (followed through `Content`/`Part` wrapping, lists, `+`, `dedent`, module constants) | it is the cached prefix, so any change invalidates the cache; and ADK sends it verbatim, so placeholders are never filled. Move the varying part to `instruction=` |
| `AGT061` | info | an instruction of ≥ 8,000 characters, no `static_instruction`, no App `context_cache_config` | about 2k tokens resent every request; split and cache it if the agent is multi-turn |
| `AGT062` | **error** | `ContextCacheConfig` out of bounds (`cache_intervals` 1–100, `ttl_seconds` > 0, `min_tokens` ≥ 0) or an unknown field; a name bound to a constant is followed | building the App raises `ValidationError` |
| `AGT063` | info | caching on, and every eval case is one turn with no expected tool call | each session makes one model request, and the first only records a fingerprint: the suite cannot show a cache hit |
| `AGT065` | warn | a plugin imported from `google.adk.plugins._…` | a private module path; import from `google.adk.plugins` (`ToolCallIntegrityPlugin` / `Error` need 2.11+) |
| `AGT066` | **error** | `ToolCallIntegrityPlugin` with a resolved runner older than 2.11 (reported by discovery) | the import fails before the agent loads; the only check gated on 2.11 |
| `AGT067` | info | `context_cache_config` is set but the estimated static prefix (instruction chars / 4 plus about 60 tokens per bound tool, exposed as `cache_prefix_tokens_estimate`) is below `max(min_tokens, 2048)`; skipped when the prefix is built at runtime | ADK creates a cache only once the previous request reached `min_tokens`, and the model floor is 2048 (Gemini 2.5) or 4096 (Gemini 3), so early turns never qualify and later hits are mostly history; grow the procedure, lower `min_tokens` only above the floor, or drop the config. The upstream `cache_analysis` sample earns this note (about 3,370 tokens against `min_tokens=4096`) |

No `AGT064`: `global_instruction` is `AGT002`. `AGT020` does not fire when only
`static_instruction` is set.

## Skills (`AGT070`–`AGT075`, `AGT083`)

What a skill is, the limits ADK enforces and the activation evals:
`../../agent-create/references/skills-and-progressive-disclosure.md`.

| Id | Severity | Trigger | Why |
|---|---|---|---|
| `AGT070` | **error** | invalid skill frontmatter: no `SKILL.md` or the skill directory is missing; `name` missing, not lowercase kebab-case, over 64 characters, or different from the directory name; `description` empty or over 1024 characters; `compatibility` over 500; `metadata` values of the wrong type | ADK raises at import (`ValidationError` or `ValueError`), so the agent never loads |
| `AGT071` | warn | a skill body over 500 lines or about 5k tokens (characters / 4) | it is loaded whole on `load_skill`; move detail into `references/` |
| `AGT072` | info | the agent instruction repeats at least 40% of a skill's distinct non-blank lines (12+ characters) verbatim | the procedure is paid for on every request, which defeats progressive disclosure; keep it in the skill only |
| `AGT073` | info | a skill description shorter than 40 characters | the description is all the model sees before loading, so it drives activation; say what the skill does and when |
| `AGT074` | info | `lifecycle_config` uses `BOUNDED` / `EPHEMERAL` or `skill_overrides` while the agent's `.env` lacks `ADK_ENABLE_SKILL_LIFECYCLE`; a known runner below 2.10 adds that `SkillLifecycleConfig` exists only from 2.10 | the modes and the cap work without the flag; it adds `unload_skill` and pruning of released skills' instructions (experimental) |
| `AGT075` | **error** | `SkillLifecycleConfig(max_active_skills < 1)`, literal or through a constant | ADK raises `ValueError` at construction |
| `AGT083` | info | two skills in the `SkillToolset`s bound to one agent (both readable, no `AGT070` problem, not registry or GCS) whose description tokens (lowercase words minus stopwords) overlap: the shorter has 4+ tokens and Jaccard ≥ 0.5 or containment of the shorter in the longer ≥ 0.8; each pair once | the model chooses a skill from `list_skills`' name and description alone (or the same list in the system instruction under `EAGER` discovery), so the broader one can take requests meant for the other. Say what each does and when, in words the other does not use, and add an activation case per skill that must load it and not its sibling |

## Context engineering (`AGT076`–`AGT079`, `AGT082`, `AGT088`)

Compaction, `include_contents`, agents as tools and artifacts:
`../../agent-create/references/context-engineering.md`.

| Id | Severity | Trigger | Why |
|---|---|---|---|
| `AGT076` | **error** | `EventsCompactionConfig` with a broken bound (`compaction_interval` > 0, `overlap_size` ≥ 0, `token_threshold` > 0, `event_retention_size` ≥ 0), an unknown field, a trigger pair half set, or no trigger pair at all | building the App raises `ValidationError`; validators identical on 2.9.2–2.12; import from `google.adk.apps.app` |
| `AGT077` | info | no `App` sets `events_compaction_config` while some eval case has 6+ invocations or a `conversation_scenario` (discovery and lint) | long sessions resend the whole history; consider compaction, and keep the long case as its test |
| `AGT078` | info | a sub-agent of an `LlmAgent` parent (a transfer target) keeps `include_contents='default'`. Children of `SequentialAgent` / `ParallelAgent` / `LoopAgent` are skipped; an `AgentTool` runs in a fresh session and is out of scope | each of its requests carries the whole conversation; set `'none'` if it only needs the handed-over turn, or call it as an `AgentTool` |
| `AGT079` | warn | a bound tool returns a string over 2,000 characters (a literal, `"..." * N`, a dict value, or a module constant) | it lands in the history and is resent on every later call; save it as an artifact and return a reference |
| `AGT082` | warn / info | an agent wrapped as `AgentTool(agent=x)` (inline or through a constant) where `x`, or an agent in its `sub_agents` tree, binds `load_memory`, `preload_memory`, `LoadMemoryTool()` or `PreloadMemoryTool()`. **Warn** on a runner ≤ 2.13; **info** from 2.14.0 and with no `--adk-version` | through 2.13.0 an AgentTool runs its agent with a fresh, empty `InMemoryMemoryService` (`tools/agent_tool.py:275`; 2.9.2 `:269`) whatever the Runner was given, so the memory tools search an empty store and find nothing; 2.14.0 (`4e0ac64e3`) shares the parent's. On 2.13.0 or earlier call the memory tool from the parent and pass what it found in the request, or reach the agent by transfer; otherwise pin `google-adk>=2.14` |
| `AGT088` | info | a task marker (`TODO`, `FIXME`, `XXX`) with a ticket reference — `b/` plus digits, `#` plus digits, a project key such as `PROJ-` plus digits, an issue-tracker URL — in an instruction (there also a bare marker line), a loaded skill's `SKILL.md` or its `references/*.md` | an agent reads that text and can go looking for the ticket or the code it names instead of doing the task. Resolve or delete it, after checking that the ticket is closed and the file history agrees (Google's "Agent Distraction"; `../../agent-create/references/context-engineering.md`) |

## Evaluation readiness

| Id | Severity | Trigger |
|---|---|---|
| `AGT052` | warn | the instruction yields no testable rule |
| `AGT053` | info | the instruction has no conditional or prohibition, so there is one path to test |
| `AGT055` | info | the agent is not statically readable: `Agent(**kwargs)`, or an export that is an object's attribute such as `root_agent = wrapper._agent`. Model, instruction and tool checks are skipped, an expected tool call counts as unverifiable rather than unknown, and the Found block says so in `agent_unresolved` / `agent_unresolved_reason` / `tools_unresolved`; run `load_agent.py` for the loaded facts |
| `GAP-EVALSET` | gap | no evalset anywhere in the project |

## Environment

| Id | Severity | Trigger |
|---|---|---|
| `ENV003` | warn | no backend configured in the agent's `.env` |
| `ENV004` | **error** | a backend selected but missing project or location |
| `ENV006` | info | the model comes from the environment and `MODEL_NAME` is unset, so the code default applies |
| `ENV013` | warn | `App.name` differs from the agent directory |
| `ENV015` | **error** / info | the app directory name fails `^[a-zA-Z0-9_]+$` (error: `AgentLoader` refuses it with `ValueError: Invalid agent name` on 2.9.2–2.14.0; 2.13.0's `adk create` writes it, 2.14.0's refuses it), or is a keyword or starts with a digit (info: it loads, but `adk create` from 2.14.0 refuses it); rename the directory and every reference |
| `ENV014` | info | (discovery) the target is an `adk-recipes` Agent-Plugins skill layer (`plugin.json`, `skills/*/SKILL.md`, `EVAL.yaml`), not an agent; check its `EVAL.yaml` with `/adk:eval-review` `validate_eval_yaml.py` |
| `ENV016` | warn / info | (discovery, `run_pytest_eval.py`; a note in `check_env.py`) tabulate older than 0.10 in the probed runner's environment: on 2.10.0-2.15.1 the pytest `AgentEvaluator` detail table raises `TypeError: NoneType takes no arguments` after scoring (warn with a pytest eval file, info otherwise; `adk eval` unaffected); install `tabulate>=0.10` (`/adk:eval-run` `pytest-agent-evaluator.md`) |

## Outside the rule set: ADK's security scope

ADK's threat model (`.github/SECURITY.md`, new in 2.16.0 (`90c839560`), `740eacc9d`) is the baseline for what a review should not wave through. ADK trusts the developer's code, config, plugins and environment; user input, model output, tool, MCP and A2A results and client-written session state are untrusted, and everything in-process runs as one identity (local code executors and bash isolate nothing). `adk web` and `api_server` do not authenticate callers through 2.16.1 (main after it, `b7ce6b24d`, requires `Authorization: Bearer <token>` when `ADK_API_TOKEN` is set, except `/health` and `/version`), so exposing them to an untrusted network without an auth proxy is the operator's problem, as is anything named "unsafe" or "local" (`UnsafeLocalCodeExecutor`, `LocalEnvironment`) and a prompt injection that bypasses no ADK protection (a write tool exposed without confirmation). Its hardening list, as review prompts: bind to 127.0.0.1; prefer container, GKE or Agent Engine executors to local ones; put write or destructive tools behind confirmation, with `ToolCallIntegrityPlugin` against a changed call after approval; keep secrets in Secret Manager and sensitive data out of session state; avoid `SessionStateCredentialService` when clients can reach session APIs (it keeps tokens in state); set `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false` where content must not reach traces; install with the pinned `constraints-3.x.txt` files. The document still lists the Agent Builder assistant in scope, which 2.15.0 removed (`e2a21ac23`).

Review prompts that go with it. **Tool parameters named like credentials**: `AutoTracingPlugin` records each tool argument as `adk.fn.arg.<name>` and leaves out only a fixed list of credential names (`api_key`, `password`, `token`, `secret`, `private_key` and a few more). Through 2.15.1 a parameter such as `stripe_secret_key`, `db_passwd` or `x_goog_signature` is recorded verbatim; 2.16.0 (`e3dbdc172`) adds `passwd`, `secret_key`, `secret_access_key`, `x_amz_signature`, `x_goog_signature` and the suffixes `_passwd`, `_secret_key`, `_secret_access_key`. Better: do not take a secret as a tool argument at all; read it from Secret Manager inside the tool. **The layer outside the process** (Google's gateway posts, below; neither names ADK): ask whether each deployed agent has its own identity, bounded by IAM and quotas, rather than one shared service account or long-lived key; whether its MCP and A2A traffic passes a gateway that checks each tool call against what the user asked (dry run first, verdicts in Cloud Logging); and whether audit logs exist to show afterwards which agent did what. None of that replaces confirmation on write tools or a callback for hard limits (`/adk:agent-create` `app-and-plugins.md`). **An A2A server's task store**: through 2.15.1 the default store behind `to_a2a(...)` and `--a2a` servers keeps every task until the process exits and, on a2a-sdk 0.3, returns a task to any caller who has its id; 2.16.0 (`a4929329c`) bounds it and serves a task only to the user who created it. On 2.15.1 or older, ask whether a multi-user server passes its own `task_store=` and authenticates callers (`/adk:agent-create` `workflow-graphs.md`).

## Reading the severities

- **error** — ADK rejects it, or the behaviour cannot work. Some stop the agent
  loading at all.
- **warn** — it runs, but not as intended, or not for much longer.
- **info** — worth knowing; no action implied.

A clean review is not a guarantee the agent works: it is a guarantee that these
specific things are not wrong. The load check (`load_agent.py`) proves it
imports; evals prove it behaves.

Nor does it say a change is worth keeping. For a change an agent proposed (a
speed-up, a rewritten instruction), reject what reads a dependency's private
internals or helps only a synthetic benchmark, as the ADK maintainers did with
their own agent's proposals (`/adk:eval-analyze` `reliability.md`).

---

Sources: `adk-python: agents/base_agent.py`, `agents/llm_agent.py`,
`agents/loop_agent.py`, `apps/app.py`, `agents/context_cache_config.py`
(`AGT062`'s bounds), `tools/function_tool.py`,
`cli/utils/agent_loader.py`, `agents/config_agent_utils.py`;
`flows/llm_flows/prompt/_instructions_utils.py` (`AGT080`: the `KeyError` for a
missing `{key}`, measured on 2.9.2 and 2.13.0); `agents/base_agent.py`
(`AGT015`: `validate_sub_agents_unique_names`, tree-wide from `6031bb1`, in
`v2.13.0`, measured on 2.12.0 and 2.13.0); `agents/llm_agent.py` (`AGT085`: the
`ValidationError` measured on 2.9.2, 2.13.0 and 2.14.0, `5e4f0e18c` in 2.15.0)
and `workflow/_node.py` (`199d95481`, `v2.4.0`);
`flows/llm_flows/tools/_agent_tools.py` and `tools/function_tool.py` (`AGT081`:
`mark_live_async_tools_non_blocking` only under `run_live`; the `run_async`
outcome measured on 2.9.2, 2.12.0 and 2.13.0); `tools/agent_tool.py` (`AGT082`:
the sub-runner's memory service captured at runtime on 2.9.2, 2.13.0 and 2.14.0;
`4e0ac64e3`, in 2.14.0); `cli/utils/agent_loader.py` (`ENV015`, measured
on 2.9.2, 2.13.0 and 2.14.0; `adk create` check `3655990f6`, in 2.14.0);
`tools/function_tool.py` (`AGT086`: members measured on 2.13.0 and 2.14.0, `82fe029`);
`evaluation/llm_as_judge_utils.py` (`AGT087`, 2.14.0; `dd7161f7a` read on main `efc7717bf`, in 2.15.0); `agents/mcp_instruction_provider.py` (`AGT089`, `889ddd313`, measured on 2.15.0 and 2.14.1);
`adk-docs: docs/tools-custom/function-tools.md`, `docs/sessions/state.md`,
`docs/2.0/index.md`, `docs/context/caching.md` (`AGT060`–`AGT063`, `AGT065`–`AGT067`),
`docs/live/tools.md` (`AGT081`); `skills/prompt.py` (`format_skills_as_xml`) and
`tools/skill_toolset.py` (`AGT083`: name and description only, measured on 2.9.2
and 2.13.0; thresholds set above the most similar upstream sibling pair, J 0.33 /
C 0.50); "Five rules for evaluating agent skills before they bloat your context
window", Weinmeister and Blount, Google Cloud Blog, 2026-11-03,
https://cloud.google.com/blog/topics/developers-practitioners/evaluate-agent-skills-before-they-bloat-your-context-window
(`AGT083`); `AGT084`'s thinking family is this plugin's (adk-docs lists none),
after "Cost per task: Using cheap classifiers to route across Gemini models and
thinking levels", Villani, Google Developers Blog, 2026-11-03,
https://developers.googleblog.com/cost-per-task-using-cheap-classifiers-to-route-across-gemini-models-and-thinking-levels/; `adk-recipes: AGENTS.md` (`AGT005`, the model-deprecation
policy — the sole source for it). Reviewing agent-made changes: Weale, Yang and Biernat,
"Optimizing a 200,000-line Python codebase overnight with Gemini 4 Argon", Google
Developers Blog, 2026-10-13,
https://developers.googleblog.com/optimizing-a-200000-line-python-codebase-overnight-with-gemini-4-argon/
(paraphrased). `AGT088`: Sam Saccone and Madhuri Garikapati, "Agent Distraction",
Google Developers Blog, 2026-11-06, https://developers.googleblog.com/agent-distraction/
(paraphrased; no figures reproduced). `AGT003` base URL: `agents/llm_agent.py`, the
rejection measured on 2.9.2, 2.13.0, 2.14.0 and 2.14.1. Security scope: `adk-python: .github/SECURITY.md` at main `bee78e7ce`, unchanged since `2b90353cd` (`740eacc9d`; Apache-2.0, paraphrased), in tag `v2.16.0` (`90c839560`); credential names: `utils/_credential_names.py` at tag `v2.15.1` and in 2.16.0 (`e3dbdc172`). A2A task store: `a2a/utils/_bounded_task_store.py` at main `a7a1f24f5` (`a4929329c`, in 2.16.0). `ENV016`: `evaluation/agent_evaluator.py` `_print_details`, fixed by `0cbbe7ca4` in 2.16.0. `AGT091`: `workflow/_workflow.py` (`f04b5fe42`, in 2.16.0), the `ValidationError` measured on the 2.16.0 wheel, the assignment accepted on 2.15.1. `AGT090`: `models/anthropic_llm.py` (`_build_anthropic_kwargs`, `_client_rejects_sampling`; 2.15.1 `debf43da4`, main `1c384506e`), the `TypeError` measured on 2.9.2, 2.14.1 and 2.15.0 with anthropic 1.17.0 and on 2.15.0 with 2.0.0 and 2.14.0. Gateway and identity prompts: Ritika Nigam, Deepti Sehrawat and Pranav Bhagwat, "Did the user ask for this? Securing AI agents against intent hijacking with Semantic governance policies", Google Developers Blog, 2026-11-23, https://developers.googleblog.com/did-the-user-ask-for-this-securing-ai-agents-against-intent-hijacking-with-semantic-governance-policies/; Chandu Thota and Brad Calder, "Built for trust and control: Powering the next wave of AI agents across Google Workspace and Google Cloud", Google Cloud Blog, 2026-11-25, https://cloud.google.com/blog/products/identity-security/deploying-agents-safely-in-your-enterprise (both paraphrased; no ADK content; no figures reproduced). `AGT092`-`AGT094`: `plugins/multimodal_tool_results_plugin.py` and `save_files_as_artifacts_plugin.py` (`372c89a1a`), `workflow/_workflow.py` (`2fbd38dfb`), `evaluation/local_eval_service.py` (`0d3e18583`), each read and measured on the 2.16.0 wheel and main `edf3caa80`, and reproduced on 2.16.1 (`cac3311a4`), which has none of the fixes. `AGT095`: `workflow/utils/_workflow_graph_utils.py` (`build_node`), measured on 2.16.1 and main `ca937f769` (`137176d22`). `AGT096`, `AGT097`: `labs/classifiers/` and `integrations/{openai,typesafe}/` on 2.13.0-2.16.1 and main `328df69ee` (`2b46f6625`, `72988bf4b`), measured. `AGT098`: `tools/function_tool.py` (`check_require_confirmation`) and the `before_tool_callback` contract, read. `ADK_API_TOKEN`: `cli/api_server.py` (`b7ce6b24d`, main after 2.16.1), read.
