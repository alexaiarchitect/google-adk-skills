# Where the evidence is

## `adk run --jsonl`

```bash
adk run <agent-dir> --jsonl "the request that fails" > /tmp/run.jsonl
```

One JSON event per line, with aliased (camelCase) keys. **Without `--jsonl` the
command prints text parts only**, so tool calls and tool errors are invisible —
which is why a "the agent did nothing" report so often turns out to be a tool
that returned an error nobody saw.

Useful fields per event: `author`, `invocationId`, `content.parts[].functionCall`,
`content.parts[].functionResponse`, `content.parts[].text`, and the node path in
a workflow.

**Read the node path from `nodeInfo.path`.** The event is dumped with
`by_alias=True`, so the nested `node_info.path` field serializes camelCase like
everything else. `adk run --jsonl` then *also* injects a flat top-level
`node_path` as a convenience, and orders it near the front for readability — but
only when the path is non-empty, and only from this one code path. Anything else
that serializes an `Event` (the dev-UI trace routes, a session file, an eval
result) gives you `nodeInfo.path` alone. So: read `nodeInfo.path`, and treat
`node_path` as a fallback rather than the other way round.

Other flags worth knowing: `--save_session` writes the session for later capture,
and `--resume` takes that saved session back in, shows it and lets you continue.
`--replay` takes a different file, `{"state": {...}, "queries": [...]}`: it
creates a new session from that state, runs the queries in order and exits. A
replay re-asks the user's turns, it does not reproduce the old run: once a tool
writes somewhere real, the outside data has moved on, or a later turn answered
something the agent said, the replay drifts from the original, so mock such tools
before reading a replayed difference as a fix (Melnyk and Secchi, below).

Logs go to `$TMPDIR/agents_log/agent.latest.log`, not the terminal; `adk web`
does the opposite. The directory is `tempfile.gettempdir()`, so it is platform
dependent — `/tmp` on Linux, a private per-user directory on macOS, and the
`.latest.log` part is a symlink to a timestamped file. Do not guess it: ADK
prints `Log setup complete: <path>` and `To access latest log: tail -F <path>`
at startup, and if the symlink could not be created the second line names the
real file instead.

## A tool failure does not raise

ADK converts a missing argument, a rejected confirmation or a tool-side failure
into a **function response carrying an `error` key**, and the run continues. So:

- the agent looks like it ignored the tool;
- the final answer is often still plausible;
- nothing in the terminal says anything went wrong.

Look for `functionResponse` payloads with `error`, or a `status` of `"error"`.
`analyze_trace.py` lists them, deduplicated.

Three failures hide their cause. Through 2.16.1 an OpenAPI tool (`RestApiTool`)
called with an empty, blank or `None` path parameter still sends the request, to
`/claims/`, `/claims/%20%20` or `/claims/None`, and the model sees only whatever
that route answers; 2.17.0 (`5745c06fa`) returns an error that names the
parameter and sends nothing. Through 2.17.1 an OpenAPI spec that declares
`servers` on a path or an operation is called at the root server anyway, so the
request goes to the wrong host (main after 2.17.1, `ebdb2f0cc`, honours them;
until then give each server a spec of its own with a root `servers` entry). And
through 2.16.1 a streaming model call the API rejects inside a workflow can
surface as `ResponseNotRead` instead of the API's own error, which 2.17.0 keeps
(`d95678cb3`).

## The dev UI

```bash
adk web <agents-dir>
```

The **Trace** tab groups spans by user message; clicking a row shows the event,
the request, the response and the graph. The **Eval** tab runs cases and shows
actual against expected.

Trace endpoints, if you want them programmatically:

```
GET /dev/apps/{app}/debug/trace/session/{session_id}
GET /dev/apps/{app}/debug/trace/{event_id}
```

Spans are **in memory only** — restarting the server loses them. Only `adk web`
registers these routes; `adk api_server` returns 404.

## Spans and what they carry

**2.13 changed the default schema** to the OpenTelemetry GenAI semantic
conventions ("v2", `otel_semconv_1_44`). One run, as measured on 2.13.0:

```
invoke_workflow claims_agent          gen_ai.workflow.name, gen_ai.conversation.id
  invoke_agent claims_agent
    generate_content <model>          gen_ai.request.model, gen_ai.provider.name, gen_ai.tool.definitions
    execute_tool lookup_policy        gen_ai.tool.name, gen_ai.tool.call.id, gen_ai.tool.type
    generate_content <model>
```

`invoke_workflow` replaces the old `invocation` root, there is **no `call_llm`
span**, and `gen_ai.system` became `gen_ai.provider.name`. Message content is
**off by default**: set `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=SPAN_ONLY`
(or `SPAN_AND_EVENT`) and `generate_content` gains `gen_ai.input.messages`,
`gen_ai.output.messages` and `gen_ai.system_instructions` — the ground truth for
*what the model actually received* — while `execute_tool` gains
`gen_ai.tool.call.arguments` and `gen_ai.tool.call.result`. A value of `true`
sends content to log records only (`EVENT_ONLY`), not to spans. On v2 that is the whole switch, with
no other opt-in (2.15.1 `telemetry/context.py`; adk-docs `ac1af2cce` now says the same). On schema v1
the semconv content attributes also need `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental`
(or `TelemetryConfig(genai_semconv_stability_opt_in="experimental")`); without it v1 records content
only in the legacy attributes below.

**Through 2.12, or on 2.13 with `ADK_TELEMETRY_SCHEMA_VERSION_OPT_IN=otel_semconv_1_36`**
(or `1`; supported until at least 2027-03-31), the legacy tree comes back:
`invocation` › `invoke_agent` › `call_llm` › `generate_content`, and
`execute_tool` beside it, with the JSON-string attributes
`gcp.vertex.agent.llm_request`, `.llm_response`, `.tool_call_args` and
`.tool_response`; `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS` (on by default) controls
only them and live `send_data` spans (on v2 it does not keep content off `generate_content` or
`execute_tool`; the capture mode above does), and empty `"{}"` values mean capture is off, not that something failed.
A dashboard or query written against those names finds nothing under v2 — pin the
opt-in until it is migrated. `adk web`'s Trace tab still shows model content
under v2 (it rebuilds it from log records). This plugin's `analyze_trace.py`
reads `adk run --jsonl` events and result files, not spans, so neither schema
affects it.

Under both: `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` and
`gen_ai.response.finish_reasons`. Read `finish_reasons` rather than inferring from
the text: a truncated response and a refused one look similar in prose and are
different problems. `MALFORMED_FUNCTION_CALL` means the adapter dropped a tool call whose arguments
it could not use (`LiteLlm` from 2.14.0, `ApigeeLlm` from 2.15.1; `/adk:agent-review` `model-policy.md`).

**New in 2.14.0.** Under schema v2 only, 2.14.0 (`ad467193e`, `7367645c5`) adds the semconv-genai token metrics: counters `gen_ai.client.inference.usage.{input_tokens,output_tokens,cache_read.input_tokens,cache_write.input_tokens,reasoning.output_tokens}` split by `gen_ai.token.modality`, and histograms `gen_ai.client.inference.operation.{input,output}_tokens`, beside the unchanged `gen_ai.client.token.usage`; failed calls record 0 under modality `unknown`. Spans that end in an error, and compaction failures, carry `error.type` (`a96fc11b5`, `8038bd7f4`), which is the attribute to filter on when a run failed without a useful message. Through 2.13.0 neither exists. 2.14.0 also measures streaming latency (`e0b812a3d`) with two histograms in seconds, `gen_ai.client.inference.time_to_first_chunk` (from the span's start) and `gen_ai.client.inference.time_per_output_chunk` (between chunks), recorded only for SSE streaming (`StreamingMode.SSE`), not under `run_live`, and not when `opentelemetry-instrumentation-google-genai` owns the inference telemetry. And a streamed call's `generate_content` span now records the aggregated answer, not each partial chunk (`80a44111c`), so through 2.13.0 expect one output message per chunk on a streamed span (duplicated text with LiteLlm) and read the final event instead. From 2.14.0 every `get_fast_api_app()` server (`adk web`, `adk api_server`, a deployed container) continues an inbound W3C `traceparent` / `tracestate` and reads `baggage` (`f27b8f105`), so ADK's spans join the caller's trace instead of starting a new one; through 2.13.0 only the Gemini Enterprise path did. On Agent Engine its own header still wins. One behaviour change to know when spans go missing: an inbound `traceparent` whose flags are `00` (not sampled) makes the default sampler drop every ADK span of that request. In 2.14.0 the `gen_ai.client.inference.*` token counters (above) are recorded even when `opentelemetry-instrumentation-google-genai` 0.7b2 is installed (`94be06f6e`, cherry-picked as `eb20e1563`; 2.13.0 has none of them either way), and `SqliteSpanExporter(db_path=...)` (`google.adk.telemetry.sqlite_span_exporter`) stores span status and events, adding three columns to an existing file on open (`28743ecd5`). Through 2.13.0 a span read back from that file has no error status and no events, so an error trace looks clean there.

Export with `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` (install `google-adk[otel]` on
2.13+ for the OTLP exporter), or `adk web --otel_to_cloud` for Cloud Trace.
Third-party sinks read the same spans; ADK's docs link CoreWeave's Agent Lens
(from the Weave integration page), which groups an agent's conversations, turns
and tool calls.

**New in 2.15.0.** LLM spans carry `gen_ai.response.model` from the response's `model_version` when the model reports one (`ecc6b6e01`), beside `gen_ai.request.model`, so an alias such as `gemini-flash-latest` can be traced to the version that answered: read it before blaming a regression on a prompt change. The `google-adk` token in the `x-goog-api-client` and `user-agent` headers gains `+cloud_run` (when `K_SERVICE` or `CLOUD_RUN_JOB` is set; Cloud Functions 2nd gen and Knative report it too) or `+k8s` (`KUBERNETES_SERVICE_HOST`), beside Agent Engine's `+remote_reasoning_engine` (`1997a12b8`); only whether the variables are set is sent, and only to Google APIs.

On Agent Engine the same telemetry feeds Agent Anomaly Detection, which reads the traces and logs the agent already emits. Its walkthrough sets three variables at deploy: `GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY=true`, `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental` and `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=EVENT_ONLY` (content as log events). Send one request after the deploy: an agent that has served none is not discovered, and sessions from before it shows as Active are never analysed. Its findings (a severity per session and per invocation, a likelihood, a reasoning, suggested fixes) can differ between runs because the detectors are models: treat one as a lead, reproduce it with `adk run --jsonl` or a case, and re-test. A token-misuse finding (Islas, below) is the clearest example: it names a session that completed without an error but spent far beyond its task, with a severity, a probability, an explanation and suggested fixes. Pull that session's turns and per-turn token counts, replay the user's turns as an evalset case, and assert on model calls, tool calls and tokens for that case (`/adk:eval-create` `behavioral-tests.md`), so the fix is proved by a case and not by the finding going quiet.

Off Google Cloud the same detection applies (Alagar and Chaudhary, below; Private Preview, ADK for Python only, model-independent): an agent on ADK 2.12.0 or later with the Google Cloud exporters, running on AWS Lambda, Microsoft Foundry or on premises, is covered once its telemetry reaches the Google Cloud project through the Telemetry API (`telemetry.googleapis.com`), authenticated with Workload Identity Federation rather than a service-account key. Set `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental`, `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=EVENT_ONLY`, `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false` (content goes to log events, not span attributes; on the v2 default it is the `EVENT_ONLY` mode that keeps content off spans, the `ADK_CAPTURE_...` variable covers only v1's legacy attributes), `OTEL_SERVICE_NAME=<agent name>` and `OTEL_RESOURCE_ATTRIBUTES` with `cloud.provider`, `cloud.platform`, `cloud.region` and `faas.name`. The agent shows up in the monitored list after a short delay and must be enabled (by hand or by auto-enrolment) before its sessions are analysed; findings for an outside agent appear only in the Agent Anomaly Detection console.

**New in 2.16.0 (`90c839560`).** A `gen_ai.client.inference.duration` histogram (seconds, `error.type` on failure) is recorded beside `gen_ai.client.operation.duration` on both schemas, except when `opentelemetry-instrumentation-google-genai` records the call (`8d064dc91`); ADK marks its inference span so util-genai 1.3b0 and later does not record it twice (`8c0d2f880`). Thought parts appear as `{"type": "reasoning"}` in `gen_ai.*.messages` when `ADK_EXPERIMENTAL_TELEMETRY_FEATURES=reasoning` is set, and stay `text` parts otherwise (`0019b8658`). With content capture off, history is no longer serialized for spans at all (`825a44c5d`, a speed-up; emitted telemetry is unchanged).

## Production sessions in BigQuery

For a failure seen in production, `BigQueryAgentAnalyticsPlugin` (`google.adk.plugins`)
keeps what a sampled trace or a log line loses: every agent, model and tool event
as a row in a table you own (`agent_events` by default), linked by `span_id` and
`parent_span_id`, with `latency_ms` and the model's `usage_metadata`. Rebuild the
suspect session as its full tool-invocation tree (which call came from which
model turn, with which arguments and response), then split tokens per turn:
prompt, cached, thought and output apart. A turn whose thought tokens dwarf its
answer points at the thinking budget (`AGT084`); a stable prefix with no cached
tokens points at the cache; a turn that grows every time points at history. From
2.15.0, rows from a nested `AgentTool` run carry `parent_session_id`
and `parent_invocation_id` under `attributes.adk` (`5ce1d0c15`). Which content
gets logged is a decision, not a default to accept (`/adk:agent-create`
`app-and-plugins.md`); the eval views over the same table are in
`/adk:eval-analyze` `result-schema.md`.

## Eval results

`<agent_dir>/.adk/eval_history/*.evalset_result.json` holds, per case, both the
**actual** and the **expected** invocation — which is what makes a divergence
point computable after the fact, without re-running anything.

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/analyze_trace.py --result <agent-dir>/.adk/eval_history --eval-id <id>
```

## Reasoning trace versus system trace

Two different records of the same run, answering different questions:

| | Reasoning trace | System trace |
|---|---|---|
| What it is | the agent's decisions: model turns, function calls with their arguments, function responses, transfers, node paths | the infrastructure's view: OpenTelemetry spans with timings, token counts, finish reasons, the exact request sent to the model |
| Question it answers | *did it do the right thing, in the right order, with the right values?* | *why was it slow, expensive, truncated, or fed the wrong context?* |
| Where it lives in ADK | `adk run --jsonl` events; the session (`--save_session`); `actual_invocation` in `.adk/eval_history/*.evalset_result.json` | spans from `adk web`'s Trace tab and the `/debug/trace` routes, an OTLP exporter, or Cloud Trace via `adk web --otel_to_cloud` |
| What reads it | trajectory metrics, rubric judges, `analyze_trace.py` | you, and whatever latency or cost dashboard the exporter feeds (the eval efficiency metrics read the events' `usage_metadata`, not spans) |

Start with the reasoning trace: most agent failures are decisions, and the
divergence point is there. Open the system trace when the decisions look right
and the outcome is still wrong — a `MAX_TOKENS` finish, a request missing the
instruction you thought it had, a call that took forty seconds — or when the
question is cost. Prompt tokens served from a context cache show on the
`generate_content` span as `gen_ai.usage.cache_read.input_tokens`, and on the
event as `usageMetadata.cachedContentTokenCount`.

## Which to reach for

| Question | Source |
|---|---|
| what did the agent do? | `adk run --jsonl` |
| did a tool fail? | the function responses in that trace |
| what did the model actually receive? | `gen_ai.input.messages` with content capture on (v2), or the `llm_request` attribute (v1) |
| why did the case fail? | the eval result file |
| does it fail every time? | five runs, then pass@k |
| did this used to work? | conformance recordings, or an older result file |

---

Sources: `adk-python: cli/cli.py` (`_print_event`, `--jsonl`), `events/event.py`
(`node_info`, the camelCase alias generator), `cli/utils/logs.py`
(`log_to_tmp_folder`), `cli/dev_server.py` (trace routes), `telemetry/`,
`flows/llm_flows/functions.py`, `evaluation/eval_result.py`;
`telemetry/_token_usage.py` (`gen_ai.usage.cache_read.input_tokens`, read on
2.11.0); `telemetry/_schema_version.py`, `telemetry/context.py`
(`ContentCapturingMode`), `telemetry/_stable_semconv.py`, read in the installed
2.13.0 wheel, and the span tree measured on 2.12.0 and 2.13.0 with an in-memory
exporter (schema v2 is `adk-python` commit `7838488`, in `v2.13.0`);
`adk-docs: docs/observability/*`, `docs/integrations/weave.md` (Agent Lens,
`cc53b6c14`); in 2.14.0 (tag `93814c347`): the four telemetry commits above (read at
`dfd534a88`), `telemetry/_metrics.py` and `telemetry/_instrumentation.py`
(`e0b812a3d`, `80a44111c`), `cli/fast_api.py` and
`telemetry/_agent_engine.py` (`f27b8f105`), `telemetry/_genai_instrumentor.py`
(`eb20e1563`) and `telemetry/sqlite_span_exporter.py` (`28743ecd5`); `SqliteSpanExporter(*, db_path)` read in the 2.13.0 wheel. The reasoning-trace / system-trace
distinction is paraphrased from Vlad Kolesnikov, "From 'vibe checks' to
continuous evaluation: engineering reliable AI agents", Google Cloud blog,
2026-02-28,
https://cloud.google.com/blog/topics/developers-practitioners/from-vibe-checks-to-continuous-evaluation-engineering-reliable-ai-agents.
BigQuery rows: `plugins/bigquery_agent_analytics_plugin.py` read at tag
`v2.14.1` (`table_id`, `parent_span_id`, `latency_ms`, the `usage_metadata` token
columns) and at main `287c0b0e6` (`5ce1d0c15`, in 2.15.0). In 2.15.0 (tag `802db43ab`):
`telemetry/tracing.py` (`ecc6b6e01`) and `utils/_client_labels_utils.py` (`1997a12b8`). Content capture per schema: `telemetry/context.py`, `tracing.py`, `_schema_version.py` probed at tag `v2.15.1`; `adk-docs: docs/observability/logging.md` (`ac1af2cce`). In 2.16.0 (tag `90c839560`, first read at main `bee78e7ce`): `telemetry/` (`8d064dc91`, `8c0d2f880`, `0019b8658`, `825a44c5d`). Main `edf3caa80`: `tools/openapi_tool/openapi_spec_parser/rest_api_tool.py` (`5745c06fa`; the three URLs measured on the 2.16.0 wheel) and `workflow/_errors.py` (`d95678cb3`, read only); both absent from `v2.16.1` and in tag `v2.17.0`. Per-operation servers: `tools/openapi_tool/openapi_spec_parser/openapi_spec_parser.py` (`ebdb2f0cc`; the root URL measured on 2.16.1, the declared ones on main `328df69ee`; not in tag `v2.17.1`, still on main `0a39bd4e6`). `adk run` flags: `cli/cli_tools_click.py` (`--replay`, `--resume` help) and `cli/cli.py` (`InputFile`: `state`, `queries`) at tag `v2.17.1`. Replay drift: Dima Melnyk and Elia Secchi, "The Outer Loop, Insights First: An Ambient Quality Agent That Diagnoses Your Production Agent", Google Developers Blog, 2026-10-08, https://developers.googleblog.com/the-outer-loop-insights-first-an-ambient-quality-agent-that-diagnoses-your-production-agent/ (paraphrased, no figures reproduced). Malformed calls: `models/lite_llm.py`, `models/_malformed_function_calls.py` (`6a4ba6adf`, tag `v2.15.1`). Tool-invocation trees and
per-turn token splits as evidence: Kate Grinevskaja and Snigdha Jha, "New AI
agent observability and governance across BigQuery and Looker", Google Cloud
Blog, 2026-11-14,
https://cloud.google.com/blog/products/data-analytics/enterprise-ai-agent-observability-with-bigquery-and-looker
(paraphrased; no figures reproduced). Anomaly-detection telemetry, discovery and non-deterministic findings:
Achuth Narayan Rajagopal and Derek Luan, "Securing Your Agents: A Hands-On Guide
to Agent Anomaly Detection", Google Developers Blog, 2026-11-16,
https://developers.googleblog.com/securing-your-agents-a-hands-on-guide-to-agent-anomaly-detection/
(paraphrased; the variable names are as the article sets them, not measured here).
Off-Google runtimes: Gopi Subburaja Alagar and Arvind Chaudhary, "Agent Anomaly
Detection: Safeguarding agents across other clouds", Google Developers Blog,
2026-11-20,
https://developers.googleblog.com/agent-anomaly-detection-safeguarding-agents-across-other-clouds/
(paraphrased; the variable names are as the article sets them, not measured here; no figures reproduced).
Token-misuse findings as cases: Kevin Islas, "Catch token misuse with Agent Anomaly Detection", Google Developers Blog, 2026-12-03, https://developers.googleblog.com/catch-token-misuse-with-agent-anomaly-detection/ (paraphrased; no figures reproduced).
