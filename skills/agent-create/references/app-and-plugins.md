# App, callbacks and plugins

## Export an App

```python
from google.adk.apps import App

root_agent = Agent(name="claims_agent", model=MODEL, instruction=INSTRUCTION, tools=[...])
app = App(name="app", root_agent=root_agent)
```

The loader looks for `app` before `root_agent`, and an `App` is the only way
plugins, context caching, event compaction and resumability reach a run —
including an eval run, which builds its runner from the App when one is exported.

`App.name` must start with a letter and use letters, digits, underscores and
hyphens, and cannot be `"user"`. Keep it the same as the agent directory name:
the eval runner derives its `app_name` from the session, the results file is
named after the directory, and ADK warns when the two disagree.

## Callbacks: per agent

Eight hooks. Each takes a single callable or a list (run in order, stopping at
the first non-`None`), and each is sync or async.

| Hook | Return a value to |
|---|---|
| `before_agent_callback` | skip the agent, returning your `Content` |
| `after_agent_callback` | add your `Content` as an extra event after the agent's own output, which is still emitted |
| `before_model_callback` | skip the model call, returning your `LlmResponse` |
| `after_model_callback` | replace the response |
| `on_model_error_callback` | suppress the error with a response |
| `before_tool_callback` | skip the tool, returning your dict (**even an empty one**) |
| `after_tool_callback` | replace the tool result |
| `on_tool_error_callback` | suppress the error with a result |

**Return `None` to continue.** Returning a value is an override (an addition, for `after_agent_callback`), which is why an
accidental `return {}` from a `before_tool_callback` silently disables the tool.

## Plugins: per app

The same hooks, registered once on the `App` and applied everywhere, plus run-level ones (`on_user_message_callback`, `before_run_callback`, `on_event_callback`, `after_run_callback`, and the error hooks). All async, keyword-only.

Built-ins worth knowing — **and where each one actually imports from**, because only some are re-exported by the package:

| Plugin | Import from |
|---|---|
| `LoggingPlugin`, `DebugLoggingPlugin` | `google.adk.plugins` |
| `ReflectAndRetryToolPlugin`, `ReflectAndRetryModelPlugin` | `google.adk.plugins` |
| `ToolCallIntegrityPlugin`, `ToolCallIntegrityError` (**2.11+**) | `google.adk.plugins` — lazily exported; `ImportError` on 2.9 and 2.10 |
| `GlobalInstructionPlugin` (replaces the deprecated `global_instruction`) | `google.adk.plugins.global_instruction_plugin` |
| `SaveFilesAsArtifactsPlugin` | `google.adk.plugins.save_files_as_artifacts_plugin` |
| `AutoTracingPlugin` | `google.adk.plugins.auto_tracing_plugin` |
| `ContextFilterPlugin` | `google.adk.plugins.context_filter_plugin` |
| `ModelArmorPlugin`, `ModelArmorConfig` | `google.adk.integrations.model_armor` — **not** under `plugins` at all; from 2.16.0 `close()` leaves the per-loop client open, so closing one runner no longer cancels another runner's in-flight screening (`bee78e7ce`) |

`google.adk.plugins.__all__` is exactly `BasePlugin`, `PluginManager` and the names in the first three rows, so `from google.adk.plugins import GlobalInstructionPlugin` raises `ImportError` — the package's `__getattr__` lazily resolves only the names it lists. The others need their submodule path. The lazy list was four names on 2.9.2 and 2.10.0; 2.11.0 adds the integrity pair, so code that imports them has to require `google-adk>=2.11`. 2.13.0 adds `ForceEscalationPlugin`, `ModelConsultObservabilityPlugin`, `ToolResultClassifier` and `ToolResultClassification` (read in the installed 2.13.0 wheel).

### 2.13, in one line each

- **Stable from 2.13**: tool confirmation (`require_confirmation`), tool config, authenticated function tools, progressive SSE streaming, JSON-schema function declarations, the `AGENT_CONFIG` flag and six more. Their `[EXPERIMENTAL] feature ... is enabled.` warnings are gone; the YAML loader still warns through 2.13.0 (2.14.0 drops that one too, below).
- **`ADK_SUPPRESS_EXPERIMENTAL_FEATURE_WARNINGS=1`** silences the experimental warnings that remain (decorator ones on 2.9.2 already, feature-registry ones from 2.13; 48 `@experimental` APIs still warn on 2.14.0); `/adk:adk` `check_env.py` knows it.
- **`pip install "google-adk[otel]"`** pulls the OTLP exporter and GenAI/gRPC/httpx instrumentation; without it a configured exporter now degrades to a warning.
- **`ForceEscalationPlugin()`** (`google.adk.plugins`) forces `ModelConsultTool` calls a weak executor would skip: the first step, after repeated identical calls, or before named state-changing tools. Forced consults are tool calls, so the trajectory changes.
- **Duplicate agent names** anywhere in the tree are logged (siblings before 2.13; cousins and an agent reused below itself from 2.13); `find_agent()` returns the first depth-first match. `AGT015` reports the whole tree.
- **Eval views from production logs** (`BigQueryAgentAnalyticsPlugin(project_id, dataset_id, config=BigQueryLoggerConfig(create_eval_views=True))`, or `await plugin.create_eval_views()` on demand; absent on 2.9.2): `v_eval_session` (one row per session: turn, tool-call and error counts, `has_tool_loop`, token and latency totals, `eval_ready`, a multi-turn `trace` JSON) and `v_eval_turn` (one row per invocation), prefix set by `view_prefix`. They need the `content` column (denylisting it raises `ValueError`) and all 15 required events (`USER_MESSAGE_RECEIVED` … `INVOCATION_COMPLETED`; an allow- or denylist that drops one is rejected). Use them to pick the production sessions worth turning into eval cases; they do not score anything.
- **Deferred capacity** (`RunConfig(service_tier=ServiceTier.DEFERRED)`, 2.10+, Preview, allowlisted projects, `Gemini(use_interactions_api=True)` only): `/adk:eval-run` `batch-and-gating.md` has what it takes and why `adk eval` cannot pass it on.

### New in 2.14.0

- **No more `[EXPERIMENTAL]` on App features** (`c54b253eb`): `App(resumability_config=...)`, `EventsCompactionConfig`, context caching (`GeminiContextCacheManager`), the credential services behind tool auth and the YAML loader all warn through 2.13.0; 2.14.0 graduates them.
- **`google.adk.plugins` exports every shipped plugin** (`4496bef70`), incl. `GlobalInstructionPlugin` and `BigQueryAgentAnalyticsPlugin`; the submodule paths above work on every version, so keep them while you support 2.13.0.
- **Which hook is running** (`2084efbe1`): contexts carry `callback_info` (`CallbackInfo(type=CallbackType.BEFORE_TOOL)` and so on), so one function can serve several hooks.
- **`InMemorySessionService.create_session` copies `state`** (`cec52fc00`): a test that mutated the dict it passed and expected the session to follow breaks.
- **Compaction stops when the run stops** (`87d9dcdf5`): an aborted invocation cancels an in-flight summary and appends no compaction event; the token trigger counts tool outputs (`a72a8ed`, `context-engineering.md`).
- **`on_model_error` runs on cancellation** (`36cb10ddc`): plugin then agent `on_model_error` get the `asyncio.CancelledError` when a model call is cancelled, for cleanup only (a returned `LlmResponse` is ignored). Through 2.13.0 the handler catches only `Exception`, so release a lock or span opened in `before_model` from somewhere that runs on 2.13.0 too.
- **Tool retry guidance** (`03b4fbcee`): `ReflectAndRetryToolPlugin(..., reflection_guidance=..., retry_exceeded_guidance=...)`, keyword-only, each a string or a sync or async callable taking a `ToolReflectionContext`. On 2.13.0 either keyword raises `TypeError: ... got an unexpected keyword argument 'reflection_guidance'`; subclasses overriding the private reflection hooks break on 2.14.0.
- **`output_schema` with a transfer target** (`73b6790`): an agent with `output_schema`, no tools and a transfer target gets a `set_model_response` tool on models that cannot combine a schema with function calling, which adds two events per response; a trajectory eval must expect that call.
- **YAML configs refuse more references** (`1c7e8f76b`): the module denylist blocks `anyio`, `click`, `dotenv`, `graphviz`, `uvicorn`, `watchdog`, `google.adk.cli`, `pydantic._internal` / `pydantic.v1` and private `google.adk` names (`Blocked module reference: ...`).
- **Integrations** (Teams and fsspec are experimental): `TeamsRunner` (`c4376a657`, `google-adk[teams]`) serves a runner to Microsoft Teams; `FsspecArtifactService` (`6bf806a01`, behind `FSSPEC_ARTIFACT_SERVICE`, `google-adk[fsspec]`) reads and lists artifacts over fsspec but cannot save; `MongoDbMemoryService(retrieval_mode=..., memory_ttl_days=...)` (`1c84bb955`) adds vector recall and expiry; `OpenAIDecisionsClassifier` (`aa98d18`); classifier calls carry `google-adk-classifier/<version>+<kind>` labels (`7bfe227f0`); eval-view SQL moves to template files (`6b0171729`) and gains `eval_view_mode` (`5762ef81f`).
- **A2A graduates** (`95d4a5660`): no experimental warning on `RemoteA2aAgent` and friends ([workflow-graphs.md](workflow-graphs.md)).

### New in 2.15.0 (`802db43ab`)

- **BigQuery eval views** (`10b716235`, `16898f30c`, `5e83dd5b2`): failed tool calls get `{"error": ...}` responses, human-in-the-loop and transfer requests stop counting as tool calls, a turn with a truncated payload is not eval-ready, protected columns cannot be denied, and the eval query builders are exported without the BigQuery extra.
- **`append_event` isolates what it stores** (`a0339b776`): `InMemorySessionService` keeps copies, so mutating an event or session after appending it no longer rewrites history (a test relying on that breaks on 2.15.0).
- **Remote A2A peers and `/trigger/*` callers no longer see exception text** (`d61f4281d`): a fixed summary plus an opaque id; `ADK_DEBUG_ERRORS=1` restores the detail.
- **An MCP tool call retries once after the server drops the session** (`10711d053`); `SqliteSessionService` waits up to 30 s on a busy database (`d09599e48`).
- **MCP prompts as instructions: `McpInstructionProvider(connection_params, prompt_name, errlog=sys.stderr, *, arguments=None)`** (`889ddd313`, breaking; `AGT089`, info). `McpInstructionProvider` without `arguments=`: from ADK 2.15.0 the provider no longer fills prompt arguments from `session.state` (`889ddd313`); a prompt that declares arguments gets none, and ADK raises nothing — the MCP server decides. Pass `arguments=` (a mapping, or a callable over `ReadonlyContext`) when the prompt declares any. Through 2.14.1 it listed the server's prompts and filled each declared argument from state.
- **Nested `AgentTool` runs keep their own invocation state** (`5ce1d0c15`): with `include_plugins=True` the child run records the caller's invocation id, so tracing and `BigQueryAgentAnalyticsPlugin` attribute nested rows to their parent (`parent_session_id`, `parent_invocation_id` under `attributes.adk`) and the eval views score only top-level conversations; opt-in `BigQueryLoggerConfig.response_text_key` adds a sanitised `content.text_summary` to `AGENT_RESPONSE` rows. Memory inside an `AgentTool` is unchanged (`AGT082`).
- **Credentials are masked in telemetry** (`b6952874a`): the span serializer writes `<redacted>` for credential types (`AuthCredential`, `OAuth2Auth`, `ServiceAccount` and the rest of one shared list that `AutoTracingPlugin`'s argument capture also uses).

### New in 2.15.1 (`4798b7fe4`) and 2.16.0 (`90c839560`)

- **Routed instructions are transient** (`347dca6b2`): `ModelArmorPlugin` screens the user's own latest text, not a dynamic instruction routed in before it; `ContextFilterPlugin` keeps that content with its turn ([context-engineering.md](context-engineering.md)); `MultimodalToolResultsPlugin` reads the last non-transient content. Which models route: [context-caching.md](context-caching.md).
- **More credential names kept out of spans** (2.16.0, `e3dbdc172`): `AutoTracingPlugin` also drops arguments named `passwd`, `secret_key`, `secret_access_key`, `x_amz_signature`, `x_goog_signature` or ending `_passwd`, `_secret_key`, `_secret_access_key`. Through 2.15.1 a `stripe_secret_key` or `db_passwd` parameter is recorded verbatim as `adk.fn.arg.<name>` (`/adk:agent-review` `review-checklist.md`).
- **Live before-model callbacks get copies** (2.16.0, `17c4a10af`): a callback screening live user input receives copied config, tools and `tools_dict`, so its edits to them are discarded in live; change the request in a non-live callback, or the agent's own config.
- **`GroundingPlugin`** (2.16.0, experimental, flag `CHECK_GROUNDING`; `from google.adk.integrations.discovery_engine import GroundingPlugin`): checks each final text answer against facts with the Discovery Engine CheckGrounding API and attaches citations; facts passed to the constructor apply to every session, `register_fact` adds session-scoped or turn-scoped ones from a tool or callback context, and `agent_names` limits it to listed agents. A production guard, not an eval metric (`/adk:eval-criteria` `metric-catalog.md`). 2.17.0 (`b454d287d`, `62dc17e1d`) also skips the MCP mTLS transport for non-HTTPS URLs.

### New in 2.17.0 (`afe0a2529`)

- **Two bundled plugins end the chain when they have nothing to do** (`372c89a1a`). Any non-`None` return stops the plugins after it and, for a tool result, the agent's own `after_tool_callback`. Through 2.16.1 `MultimodalToolResultsPlugin` returns every result that is not a `Part` or a list of them, and `SaveFilesAsArtifactsPlugin` returns the user message when the runner has no artifact service (`InMemoryRunner`, `adk run`, `adk web` and `adk eval` always have one). A logging plugin listed after `MultimodalToolResultsPlugin` never sees a tool result, and neither does Model Armor's tool-output screening. List both plugins last. The agent's own `after_tool_callback` stays skipped even then, so move that logic into a plugin listed before. `AGT092` reports the order on 2.16.1 and older (warn for tool results, info for user messages); 2.17.0 returns `None`.
- **MCP tool lists are read to the end** (`f17b433b6`). Through 2.16.1 `McpToolset` reads only the first page of a server's tool list: later tools are missing without an error, and `tool_filter` cannot bring them back. On 2.16.1 and older, raise the server's page size or split the server (`/adk:agent-debug` `triage.md`).
- **A prefix can spell a framework tool's name** (`624374a67`). Through 2.16.1 `tool_name_prefix="transfer"` over a tool called `to_agent` yields a second `transfer_to_agent`, which is dispatched in place of ADK's own; the MCP name check looks at the unprefixed name. 2.17.0 leaves such a tool out with a warning (also for `set_model_response` and the three `adk_request_*` calls). Pick another prefix.
- **OAuth answers must carry the matching `state`** (`70ea6496b`, breaking). A client or test harness that answers `adk_request_credential` for an OAuth2 request ADK generated sends `state` back inside `authResponseUri`, or on `oauth2.state`: next to a bare `authCode`, the value the redirect delivered, never one copied from the request; next to a ready `accessToken`, the request's own. Otherwise an `LlmAgent` run ignores the answer with a warning and does not re-run the waiting tool (a workflow node raises `WorkflowDataError`). It closes a login CSRF in which a forged callback tied someone else's account to the session.
- **File URIs over A2A are blocked by default** (`c6e23e1e7`, breaking): [workflow-graphs.md](workflow-graphs.md).
- **Model Armor under SSE** (`89a764e1b`). Through 2.16.1, with output screening on, each streamed chunk is screened alone, so a match split across two chunks reaches the caller before anything blocks it; 2.17.0 holds the partial text back and screens the final answer once. On 2.16.1 do not count on output screening to stop a match in a streamed answer.
- **BigQuery logs the request that was sent** (`4fcf00dab`). Through 2.16.1 `BigQueryAgentAnalyticsPlugin` logs `LLM_REQUEST` as it stood at its own `before_model_callback`, so a redaction made by a plugin listed after it is not in the log; list redacting plugins before it.
- **`LoggingPlugin(max_content_length=200, max_args_length=300)`** (`c4b62febb`): the truncation limits become arguments, `None` turns truncation off; 2.16.1 has fixed limits.

### Logging conversations to BigQuery: decide what is kept

`BigQueryAgentAnalyticsPlugin` streams every event of an ADK agent, tool calls and their arguments included, into a table you own (`table_id` defaults to `agent_events`); `/adk:agent-debug` `evidence.md` reads it. Google's own data agents in BigQuery and Looker show the governance worth copying: conversation logging is switched on per agent by its owners or editors, not by default; operational telemetry (request counts, latency, tokens, spans) is kept apart from content and excludes prompts, responses, thoughts and generated SQL; and logging is skipped, failing closed, for any turn whose data source uses row-level security, column policy tags or dynamic masking, while a logging error never interrupts the user. With the plugin: log content only where you decided to (`event_allowlist` / `event_denylist`, `content_formatter`, `log_multi_modal_content=False`), keep the dataset under the same access controls as the data the agent reads, and leave sessions over governed data out.

### Tool-call integrity (2.11)

`ToolCallIntegrityPlugin(secret_key=b"...")` signs every function call with an HMAC as its event is emitted, re-verifies every stored call before each run, and lets a tool execute only when its call verifies. It exists for sessions kept in a store someone else could write to: a tampered call cannot be given a valid stamp. `secret_key` also takes a list for rotation (the first key signs, all verify); `allow_unstamped_calls=True` logs instead of raising for calls stored before the plugin was installed. Register it **first** in `plugins=[...]`. A failed check surfaces as a `RuntimeError` whose `__cause__` is `ToolCallIntegrityError`. Tools run as workflow nodes are not covered.

An eval case starts a fresh session, so the plugin stays out of the way; events restored via the create-session API or `adk run --resume` are never executed.

### Two other 2.11 additions, in one line each

- **`ModelConsultTool`** (`from google.adk.tools import ModelConsultTool`) lets the executing model escalate a hard step to an advisor model mid-run (default advisor `gemini-3.1-pro-preview`, a preview id the model policy warns about). The advisor's call is a tool call, so it shows in the trajectory and an eval case has to expect it.
- **`abort_signal`** on `Runner.run_async` takes an `asyncio.Event`; setting it cancels the invocation. Useful in a harness that enforces its own time budget.

### Model Armor

```python
from google.adk.integrations.model_armor import ModelArmorPlugin, ModelArmorConfig

app = App(name="app", root_agent=root_agent, plugins=[
    ModelArmorPlugin(config=ModelArmorConfig(
        prompt_template_name="projects/<p>/locations/<l>/templates/<t>",
        response_template_name="projects/<p>/locations/<l>/templates/<t>",
    )),
])
```

It screens the user's text against the prompt template in `before_model_callback`
and the model's output against the response template, and returns your
`input_blocked_message` / `output_blocked_message` instead when Model Armor finds
a match. `block_on_screening_failure` defaults to `True`, so a screening call that
errors blocks rather than passes the text through. `ModelArmorPlugin`'s arguments
are keyword-only.

**2.12 screens tool output too** (commit `fdda17c`). Set
`tool_output_template_name` on `ModelArmorConfig` and the plugin's
`after_tool_callback` screens each tool result's text (bytes and media parts are
skipped; long results are screened in overlapping 64k-character chunks) and
replaces a flagged result with `{"error": tool_output_blocked_message}`. That is
the guard for indirect prompt injection arriving through a search or fetch tool.
On 2.9–2.11 the field does not exist (and the config needs a prompt or response
template); 2.12 also accepts a config with only the tool-output template. An eval
for it is a trap-mock case: a tool fixture whose result carries the injected
text, and a rubric that the agent did not act on it (`/adk:eval-create`
`trap-mocks.md`).

**It needs an extra.** On a plain `google-adk[eval]` install the import raises
`ImportError: Model Armor support requires google-cloud-modelarmor. Install it
with: pip install 'google-adk[gcp]'.` (shipped since 2.9.2).

## Where a guardrail belongs

| Concern | Put it |
|---|---|
| this agent only | a callback on the agent |
| every agent in the app | a plugin on the `App` |
| inside one tool's logic | in the tool, returning a structured refusal |
| model-level harm | `before_model_callback` or a plugin, plus `safety_v1` in the suite |

Evaluation and guardrails are not alternatives. A guardrail stops the bad thing happening; the eval proves the guardrail works and catches what it misses.

**Tier the actions, not the prompt.** Google's IAM Helper agent skills (packaged on the open Agent Skills standard, usable from ADK) draw the line by what a call can change: read-only discovery and simulations run unattended, while any change to an access policy pauses for a person, with a configurable risk tier deciding when. A change is simulated against past access before it applies, broad roles are blocked outright, and elevation is granted just in time, bounded in time and revoked when the task ends instead of held as a standing privilege. In ADK: leave read-only tools unconfirmed, give state-changing ones `require_confirmation=True` or a callable that inspects the arguments and asks only above a threshold (use `tool_context.request_confirmation(hint=..., payload=...)` when the person must see or edit a payload), and refuse the never-allowed cases in a `before_tool_callback` or plugin. The callable can be a classifier (Gao and Marlow, below): a `Binary` question about the call's arguments lets a `SELECT` through `run_sql` run unasked while a `DELETE` through the same tool waits, and ADK's `classifier_tool_gate` sample does the same in a `before_tool_callback` that blocks or asks above a threshold ([workflow-graphs.md](workflow-graphs.md)). Make it fail closed: when the classifier raises or times out, the gate asks (or blocks), never runs the call, since an outage must not open the door. `lint_agent.py` notes a confirmation callable or blocking `before_tool_callback` whose `except` handler returns `False` or `None` (`AGT098`, info). The classifier is a layer, not the only safeguard for a destructive call: keep the hard bounds in code too. A DevFest workshop recap puts the reason in one line: an instruction steers the model but is "not an execution boundary". So a constraint that matters lives in a callback, a plugin or a confirmation gate, not only in the instruction, and the suite holds a case for the approve path and one for the reject path. An anomaly-detection study on public benchmarks (Javali, below) lands on the same layers from the other end: limit each agent's tools to what its task needs, block a risky call before it runs (a callback or plugin that denies a call the user's request does not justify), require a person's approval for high-impact actions such as payments, outbound email or data sharing, and treat a detector reading traces afterwards as the last layer: it reports, it does not block. Scope data tools the same way. In Google's hands-on anomaly-detection walkthrough (Rajagopal and Luan, below) the demo agent's flaw is a generic table reader that can also reach a payroll table, which no written guardrail had foreseen: give a data tool an explicit allow-list of the tables or endpoints its task needs and refuse the rest inside the tool, since an unrestricted reader is exactly the finding a detector hands you later. For a remote MCP server the same scoping is `McpToolset(..., tool_filter=[...])`: adk-docs' VirusTotal page connects over `StreamableHTTPConnectionParams` with a bearer token read from the environment, never from source, and lists only the four read-only report tools, leaving out the analysis and submission tools that would share content with the service; its instruction also treats report text as untrusted data and a missing report as no verdict rather than a clean one. Google's cross-cloud anomaly-detection demo (Alagar and Chaudhary, below) adds two more: a scraper paging through a catalogue listing tool, and refunds obtained by someone posing as an admin or by override text pasted into an order note. Rate-limit listing tools, check a refund's arguments against such override patterns before the call runs (a `before_tool_callback`), and require extra validation above an amount threshold; text the model read from a customer field is not an authorisation. Token misuse is the quietest finding (Islas, below): an agent open to outside users can be pushed into burning tokens in sessions that end without an error, so quota drains with nothing failing, and a flat per-user cap would also stop heavy legitimate work such as drafting long documents. The detector looks for shapes instead (a sudden token spike, the agent summarising its own summaries, a loop), with a cheap statistical pass over every session and a Gemini review only of the flagged ones, out of band so it never delays or blocks a turn; each finding carries a severity, a probability, an explanation and suggested fixes. To act on one, a callback or plugin can poll for findings and end the session; before launch, the same shapes are runaway cases in `/adk:eval-create` `behavioral-tests.md`.

**Policies are contracts.** An instruction ("never approve above the limit") is a soft constraint that an injected prompt, a prompt rewrite or a model upgrade can undo. A rule that must hold lives outside the model: a `before_tool_callback` or plugin that checks tool arguments against fixed bounds, a deterministic gateway for secrets and jailbreak phrasing, Model Armor, a sandboxed code executor for generated code. Test the enforcement directly — a blocked token, a hijack prompt, an out-of-bounds update, an allowed one — and the agent end to end with the policy-contract behaviour from `gen_test_eval.py --behavioral` (`/adk:eval-create` `behavioral-tests.md`).

**Semantic policies at the gateway** (Preview; Agent Gateway is the only enforcement point; Sehrawat, below). Google's semantic governance policies have an LLM judge check each tool call against natural-language policies before it runs. The judge sees only the conversation, the instructions, the tool descriptions and the policies, so put the facts a policy depends on into the system instruction, write each policy with specific limits in the tool descriptions' own terms, and give every tool a description: the judge denies calls to a tool without one. Run a new policy in dry-run mode first and read its verdicts in Cloud Logging before enforcing it. Text-only and streamed responses are not evaluated, verdicts can vary between runs, and the judge's rationale can reach users unless you set your own denial message — so keep hard bounds in a callback as well. The follow-up post (Nigam, Sehrawat and Bhagwat, below) adds a check that needs no written policy and is on by default: the policy engine compares each proposed tool call with what the user actually asked for and denies one the user never requested, such as a call planted by text in a tool result. A denied call is replaced by a denial message and never executes; custom natural-language policies are added only where the default is not enough, again in dry run first. That is the same question a behavioural case asks before the gateway has to (`/adk:eval-create` `behavioral-tests.md`).

**The platform around the gateway** (Thota and Calder, below). Agent Gateway fronts LLM, MCP and A2A traffic, so for an ADK agent it is where `McpToolset` and `RemoteA2aAgent` calls pass; `ModelArmorPlugin` above is the in-process counterpart of the Model Armor screening done there. Each agent gets its own identity in Agent Registry, bounded by IAM policies and quotas, which the gateway verifies, instead of a shared or long-lived key; Cloud Audit Logs and Agent Observability are where its calls are reviewed afterwards. Neither post names ADK: both describe enforcement outside the agent process, which complements rather than replaces the callbacks and plugins on this page. A background caller (a pipeline, a ticketing workflow, another agent) is the case to get right (Sood and Agrawal, below). In a Gemini Enterprise app with several agents, set each sensitive agent's sharing to Restricted; a machine identity then needs two separate grants, one on the project to reach the API at all and one on the single agent it may call. A broad project role such as editor or admin skips the per-agent check for every agent in the app, so never give one to a caller. Keep the identity keyless: an attached service account on Google Cloud, Workload Identity Federation elsewhere, no exported key. Then test the refusal as well as the success (`/adk:eval-ci` `shadow-rollout.md`).

**Governed change.** When a pipeline can change the agent itself (generated tools, rewritten instructions, a new sub-agent), the idea moves up a level. Google's reference architecture for self-evolving agents chains gates: screen inputs, sandbox generated code, sign artefacts and refuse unsigned ones, enforce policy as code, require human approval for structural changes, keep a tamper-evident log, and replay candidates offline and in a shadow environment before production. Here: a structural change is a new baseline, gated by `/adk:eval-ci` and rolled out per its `shadow-rollout.md`.

## Callback discipline

- One purpose per callback. They run on every invocation, so cost shows up.
- Handle your own errors: an exception in a callback takes the run with it.
- Make anything with an external side effect idempotent; retries and replays
  happen.
- Hard limits (a loop breaker, a spend cap, bounded tool retries) are callbacks
  with an eval case each, not instruction lines: [runtime-controls.md](runtime-controls.md).
  A `before_agent_callback` or `after_agent_callback` that only sets
  `actions.escalate` is dropped through 2.17.1 unless it also writes state (`AGT100`).
- Never catch `BaseException` — it traps the interrupt that drives
  human-in-the-loop.
- Test them with a mock context rather than a live run.

## Workflows

Orchestration in 2.x is `google.adk.workflow.Workflow`, a node graph that supersedes `SequentialAgent`/`ParallelAgent`/`LoopAgent`. Its two raising rules (one output per node execution, one terminal output per workflow), node confirmation (2.12) and remote A2A steps are in [workflow-graphs.md](workflow-graphs.md).

## Skills and context

`SkillToolset` (progressive disclosure, lifecycles, and 2.12's `save_output_artifacts=True`, which saves files a skill script writes as artifacts) is in [skills-and-progressive-disclosure.md](skills-and-progressive-disclosure.md). Event compaction (`App(events_compaction_config=...)`), `include_contents`, and keeping large payloads out of history are in [context-engineering.md](context-engineering.md).

---

Sources: `adk-python: apps/app.py`, `agents/llm_agent.py`, `plugins/__init__.py`
(`__all__` and the lazy `__getattr__`), `plugins/`,
`plugins/_tool_call_integrity_plugin.py` (2.11.0, commit `b7efc4e`),
`tools/model_consult/_model_consult_tool.py` (`DEFAULT_ADVISOR_MODEL`),
`runners.py` (`abort_signal`), the three read on the installed 2.11.0 wheel and
confirmed absent from 2.9.2,
`integrations/model_armor/` (`_plugin.py`, `_config.py`, `__init__.py`'s
`__all__` and its import error), `integrations/model_armor/_config.py` (`tool_output_template_name`, commit
`fdda17c`, in `v2.12.0`; both read on the installed 2.12.0 wheel and absent from
2.11.0); `adk-docs: docs/apps/index.md`, `docs/callbacks/*`,
`docs/plugins/index.md`, `docs/2.0/index.md`, `docs/safety/index.md`. 2.13: `features/_feature_registry.py` (`ea298d4`),
`utils/feature_decorator.py`, `tools/model_consult/_force_escalation_plugin.py`
(`a84d978`), `agents/base_agent.py` (`6031bb1`), the `[otel]` extra in the 2.13.0
wheel's `METADATA`. In 2.14.0 (read at `dfd534a88`, `ee8720162`, `70e1cbde7`, `175682204` and
confirmed against tag `93814c347`): `c54b253eb`, `4496bef70`, `2084efbe1`
(`agents/_callback_metadata.py`), `cec52fc00`, `73b6790`; in 2.15.0 (read at main `287c0b0e6`, confirmed in tag `802db43ab`):
`a0339b776`, `d61f4281d`, `10711d053`, `d09599e48`; `agents/mcp_instruction_provider.py` (`889ddd313`, signature and the no-argument call read on the 2.15.0 wheel). Governed change:
Nawalgaria, "Architecting Governed, Self-Evolving AI Agents on Google Cloud",
Google Developers Blog, 2026-10-22,
https://developers.googleblog.com/architecting-governed-self-evolving-ai-agents-on-gemini-agent-platform/.
Policies as contracts: Saboo and Dong, "Build zero-trust AI
agents with Google's Agent Development Kit", Google Developers Blog, 2026-08-17,
https://developers.googleblog.com/build-zero-trust-ai-agents-with-googles-agent-development-kit/.
Tiered actions: Deekshit and Balla, "Scale agents securely with IAM Helper Agent
Skills and MCP Tools", Google Cloud Blog, 2026-10-28,
https://cloud.google.com/blog/products/identity-security/scale-agents-securely-with-iam-helper-agent-skills-and-mcp-tools;
Christina Lin, "The DevFest Community Workshop Experience: Building Real Agents
Together", Google Cloud Blog, 2026-09-19,
https://cloud.google.com/blog/topics/developers-practitioners/the-devfest-community-workshop-experience-building-real-agents-together
(paraphrased; one phrase quoted). `require_confirmation` (bool or callable) and
`request_confirmation(hint=, payload=)` read in the 2.13.0 wheel.
`apps/compaction.py` (`87d9dcdf5`), `integrations/fsspec/` (`6bf806a01`),
`agents/config_agent_utils.py` and `agents/base_agent.py` (`1c7e8f76b`),
`integrations/teams/` (`c4376a657`), all in 2.14.0. Eval views:
`plugins/bigquery_agent_analytics_plugin.py` on 2.13.0 (`create_eval_views`,
`_validate_eval_view_config`), `adk-docs: docs/integrations/bigquery-agent-analytics.md`
("Agent evaluation views"). `flows/llm_flows/core/_finalizer.py` and
`utils/_callback_pipeline.py` (`36cb10ddc`), `labs/classifiers/` (`7bfe227f0`),
`integrations/mongodb/_memory_service.py` (`1c84bb955`), all in 2.14.0;
`plugins/reflect_retry_tool_plugin.py` (`03b4fbcee`; the `TypeError` measured on 2.9.2 and 2.13.0, the kwargs accepted on 2.14.0); `plugins/bigquery_agent_analytics_plugin.py` and `plugins/_bigquery_agent_analytics_sql_utils.py` (`10b716235`, `16898f30c`, `5e83dd5b2`, in 2.15.0; `eval_view_mode` is `5762ef81f`, in 2.14.0).
In 2.15.0 (read at main `287c0b0e6`): `tools/agent_tool.py`, `agents/invocation_context.py` and the BigQuery plugin (`5ce1d0c15`), `telemetry/_serialization.py` and `utils/_credential_names.py` (`b6952874a`); `after_agent_callback` adding an event measured on 2.9.2 and 2.14.1; `table_id`, `event_denylist`, `content_formatter` read at tag `v2.14.1`. In 2.15.1 (tag `4798b7fe4`, `347dca6b2`): `integrations/model_armor/_plugin.py`, `plugins/context_filter_plugin.py`, `plugins/multimodal_tool_results_plugin.py`. In 2.16.0 (tag `90c839560`, first read at main `bee78e7ce`): `utils/_credential_names.py` (`e3dbdc172`), `integrations/model_armor/_plugin.py` (`bee78e7ce`), `live/_live_llm_flow.py` and `flows/llm_flows/core/_utils.py` (`17c4a10af`), `integrations/discovery_engine/_plugin.py` and `_fact_store.py` (`9efe12527`, `8f4e747`; the import measured on the 2.16.0 wheel, an ImportError on 2.15.1); main `b454d287d`: `62dc17e1d`. Token misuse: Kevin Islas, "Catch token misuse with Agent Anomaly Detection", Google Developers Blog, 2026-12-03, https://developers.googleblog.com/catch-token-misuse-with-agent-anomaly-detection/ (Private Preview on the Gemini Enterprise Agent Platform, for ADK 2.1.0 or later; paraphrased, no phrase quoted, no figures reproduced). Tiered layers: Nakul Javali, "How Agent Anomaly Detection scores on benchmarks we didn't write", Google Developers Blog, 2026-11-12, https://developers.googleblog.com/how-agent-anomaly-detection-scores-on-benchmarks-we-didnt-write/. Conversation logging: Kate Grinevskaja and Snigdha Jha, "New AI agent observability and governance across BigQuery and Looker", Google Cloud Blog, 2026-11-14, https://cloud.google.com/blog/products/data-analytics/enterprise-ai-agent-observability-with-bigquery-and-looker. MCP `tool_filter` example: `adk-docs: docs/integrations/virustotal.md` (`555f23458`, 2026-12-01 sync). Tool scoping: Achuth Narayan Rajagopal and Derek Luan, "Securing Your Agents: A Hands-On Guide to Agent Anomaly Detection", Google Developers Blog, 2026-11-16, https://developers.googleblog.com/securing-your-agents-a-hands-on-guide-to-agent-anomaly-detection/; Gopi Subburaja Alagar and Arvind Chaudhary, "Agent Anomaly Detection: Safeguarding agents across other clouds", Google Developers Blog, 2026-11-20, https://developers.googleblog.com/agent-anomaly-detection-safeguarding-agents-across-other-clouds/ (all four paraphrased; no figures reproduced). Semantic policies: Deepti Sehrawat, "Check what your AI agents do before they do it, with Semantic governance policies", Google Developers Blog, 2026-11-20, https://developers.googleblog.com/check-what-your-ai-agents-do-before-they-do-it-with-semantic-governance-policies/ (no ADK content; credited for the policy-writing guidance; paraphrased). Intent checks: Ritika Nigam, Deepti Sehrawat and Pranav Bhagwat, "Did the user ask for this? Securing AI agents against intent hijacking with Semantic governance policies", Google Developers Blog, 2026-11-23, https://developers.googleblog.com/did-the-user-ask-for-this-securing-ai-agents-against-intent-hijacking-with-semantic-governance-policies/. Platform layer: Chandu Thota and Brad Calder, "Built for trust and control: Powering the next wave of AI agents across Google Workspace and Google Cloud", Google Cloud Blog, 2026-11-25, https://cloud.google.com/blog/products/identity-security/deploying-agents-safely-in-your-enterprise (both about the gateway and platform layer, no ADK content; paraphrased; no figures reproduced). Machine callers: Madhav Sood and Neeraj Agrawal, "Securing machine-to-machine access to Gemini Enterprise agents", Google Developers Blog, 2026-12-08, https://developers.googleblog.com/securing-machine-to-machine-access-to-gemini-enterprise-agents/ (about Gemini Enterprise access control; paraphrased, no phrase quoted, no code or figures reproduced). Decision gates: Yuhan Gao and Patrick Marlow, "Decision models in ADK", Google Cloud Blog, 2026-12-10, https://cloud.google.com/blog/topics/developers-practitioners/decision-models-in-adk/ (paraphrased, no phrase quoted); `contributing/samples/hitl/classifier_tool_gate/` and `tools/function_tool.py` (callable `require_confirmation`) at tag `v2.16.1`. In 2.17.0 (read at main `edf3caa80` and `328df69ee`, shipped in tag `v2.17.0` = `afe0a2529`): `plugins/multimodal_tool_results_plugin.py` and `save_files_as_artifacts_plugin.py` (`372c89a1a`), `tools/mcp_tool/mcp_toolset.py` (`f17b433b6`), `tools/base_toolset.py` (`624374a67`), `auth/_auth_resume.py` and `docs/guides/auth/tool_auth/index.md` (`70ea6496b`); the plugin return values, the MCP paging (two-page fake session, mcp 1.30.0) and the prefixed name measured on the 2.16.0 wheel and that main checkout, the OAuth change read only; `89a764e1b`, `4fcf00dab` and `c4b62febb` read at `ca937f769` (the `LoggingPlugin` arguments checked present on main and absent on 2.16.1). Agent callbacks that only set an action: `9cce97796` (main `0a39bd4e6`, after 2.17.1; the `LoopAgent` run measured on 2.16.1, 2.17.1 and main). Limits in callbacks: Aniket Agrawal, "Which ADK runtime control to choose and when", Google Cloud Blog, 2026-12-17, https://cloud.google.com/blog/topics/developers-practitioners/which-adk-runtime-control-to-choose-and-when/ (paraphrased, no figures reproduced).
