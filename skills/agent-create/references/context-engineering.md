# Context engineering: what the model sees, and why less is better

Every model call in an ADK agent gets a request **built** from stored state:
the session's events, state, memory, artifacts, the instruction, the tool
declarations. Google's post on ADK's multi-agent context design calls that
request "a compiled view" over the storage underneath. The phrase is useful
because it says what to engineer: not the storage, which can be large and
complete, but the view, which should hold only what this step needs.

## Three principles

1. **Separate storage from presentation.** The session keeps every event; the
   request does not have to. Decide what each agent sees per call, and keep the
   full record for audit and evaluation.
2. **Build the view with explicit, ordered steps.** ADK's request processors run
   in a fixed, documented order (in 2.12.0's single-agent flow: basic settings,
   auth, confirmation, instructions, identity, compaction, contents, cache,
   planning, code execution, output schema); tools add their declarations and
   then callbacks and plugins see the result. Knowing the order is what makes
   caching and filtering predictable.
3. **Scope by default.** A sub-agent or a tool gets the minimum context for its
   job. Widening it is a decision, made per agent, with a reason.

The anti-patterns are the opposites: shovelling the raw history into every
call, putting a multi-megabyte payload into chat history, and handing a
sub-agent its whole ancestry when it needed one question.

## Compaction: a sliding window plus a summary

`App(events_compaction_config=EventsCompactionConfig(...))` replaces older
invocations with an LLM-written summary once a trigger fires. Import it from
`google.adk.apps.app` (it is not re-exported by `google.adk.apps`); through
2.13.0 the class is marked experimental and warns (2.14.0 graduates it,
`c54b253eb`).

```python
from google.adk.apps.app import App, EventsCompactionConfig

app = App(name="app", root_agent=root_agent,
          events_compaction_config=EventsCompactionConfig(
              compaction_interval=5, overlap_size=1))
```

| Field | Bound | Meaning |
|---|---|---|
| `compaction_interval` | `> 0` | compact after this many **new** user-initiated invocations |
| `overlap_size` | `>= 0` | how many preceding invocations each summary re-covers, so consecutive summaries overlap |
| `token_threshold` | `> 0` | also compact after an invocation whose prompt reached this many tokens; from 2.14.0 the count includes tool outputs added since the last model call (`a72a8ed`), so a turn with large tool results compacts sooner than on 2.13.0. Through 2.15.1 a Gemini response merged from automatic-continuation hops reports the cumulative prompt count, so the trigger fires early on those turns; 2.16.0 (`9f0ed1f83`) reads hop 0's `initial_prompt_token_count`, which events reloaded from a database session lose (a JSON round trip), so they fall back to the cumulative count |
| `event_retention_size` | `>= 0` | with the token trigger, keep this many recent raw events uncompacted |
| `summarizer` | | a `BaseEventsSummarizer`; default `LlmEventSummarizer` on the root agent's model |

All default to `None`, but the config validates as **pairs**, measured on 2.9.2
and 2.12.0: `compaction_interval` and `overlap_size` must be set together,
`token_threshold` and `event_retention_size` must be set together, and at least
one pair is required. `EventsCompactionConfig()` raises "At least one compaction
trigger must be configured"; `compaction_interval=5` alone raises "must be set
together". Unknown keys raise (`extra="forbid"`), and so does
`compaction_interval=0`.

Compaction is not free: the summary is a model call, and a summary can drop
the one constraint turn 2 stated. Test it with a case long enough to trigger it
that needs a fact from before the window (`/adk:eval-create`
`memory-tests.md`): the case fails if the summary lost it.

**Filtering instead of summarising.** `ContextFilterPlugin(num_invocations_to_keep=N)`
(`google.adk.plugins.context_filter_plugin`) trims the request to the last N
invocations, or applies your `custom_filter`; the session is untouched. Cheaper
than a summary, and lossy in a way you can predict. From 2.15.1 (`347dca6b2`) a
dynamic instruction routed into the contents does not count as an invocation start
and stays with its turn when the plugin trims.

## `include_contents`: what a transferred-to agent sees

`LlmAgent(include_contents=...)` takes `'default'` or `'none'`:

- `'default'`: the agent receives the relevant conversation history of the
  session (its branch, other agents' messages presented as context).
- `'none'`: only the current turn: the latest user input (or the message that
  handed over control) and the tool calls and responses of this turn. Prior
  turns are left out.

It matters for agents reached by **transfer** (`sub_agents` and
`transfer_to_agent`), which share the caller's session. A specialist that answers
a self-contained question should usually be `'none'`; one that continues the
user's conversation needs `'default'`. Through 2.16.1 a `'none'` agent that
follows another agent whose last event held only a thought signature or
whitespace gets no contents at all, not even the user's message, and answers
generically; main after 2.16.1 (`055991835`) skips such events. A transfer case
where the specialist answers as if nothing was asked is that bug.

## Agents as tools versus transfer

| | `AgentTool(agent)` | `sub_agents=[agent]` + transfer |
|---|---|---|
| Who keeps control | the caller; the result comes back as a tool response | the sub-agent takes over the conversation |
| What the sub-agent sees | a **fresh in-memory session** holding only the tool's `request` (or its input-schema JSON) and a copy of the caller's state (minus `_adk` keys); none of the caller's history | the shared session, filtered by its `include_contents` |
| Artifacts | forwarded to the caller's artifact service | shared |
| Memory | a **fresh, empty** in-memory store through 2.13.0 (`AGT082`); the caller's memory service from 2.14.0 | the app's |
| Plugins | the caller's, unless `include_plugins=False` | the app's |
| Eval shape | one tool call in the caller's trajectory | a `transfer_to_agent` call, then the sub-agent's calls |

**Not every sub-agent takes a transfer.** ADK never offers a sub-agent in `mode='task'` or `'single_turn'` as a transfer target; the caller delegates to it through a tool. Through 2.16.1 a model that names one in `transfer_to_agent` anyway is still routed there. Main after 2.16.1 (`edf3caa80`) refuses with `WorkflowDataError`, as it does for a parent or sibling under a parent that is not an LLM agent, so a case that expects such a transfer has to expect the delegation call instead.

So an agent-as-tool is already scoped: `include_contents` changes nothing for
its first request, because the fresh session has no prior turns. The scoping
question for an `AgentTool` is what goes into `request`: write the tool's
description so the caller passes a complete, self-contained question.

**Memory inside an `AgentTool`.** Through 2.13.0 the nested runner gets its own
`InMemoryMemoryService()` (`tools/agent_tool.py:275` on 2.13.0, `:269` on 2.9.2),
whatever memory service the App or Runner was given, so a `load_memory` or
`preload_memory` bound to the wrapped agent searches an empty store and finds
nothing, with no error (measured). From 2.14.0 (`4e0ac64e3`) the sub-agent shares
the caller's memory service under the caller's app name (measured). On 2.13.0 or
earlier, call the memory tool from the caller and put what it found into
`request`, or reach the specialist by transfer; `lint_agent.py` warns there
(`AGT082`; info from 2.14.0). 2.14.0 also passes the caller's `temp:` state to the
child (`12c7bed76`), returns `input_schema` validation errors to the model instead
of raising, and compacts the nested history at the caller's threshold.
**New in 2.15.0 (`802db43ab`):** `AgentTool`
closes the child runner in a `finally` block (`73cfd62ed`; through 2.14.1 a
delegation that raised or was cancelled left that runner and its toolsets, an MCP
connection for one, open, which piles up over a long eval batch), and aliased
`input_schema` fields survive the re-validation (`90d352bdf`).

**Heavy generation in its own sub-agent.** Google's A2UI and CopilotKit
walkthrough (an ADK `LlmAgent` served to a web client through `ag_ui_adk`) makes
the same scoping argument for generated interfaces: the component catalog and
the protocol rules live in a dedicated UI sub-agent, so the main agent's context
never carries them. Two more of its habits travel to any structured output: check
what the user typed on the client before it costs a model turn, and when a
generation fails validation, send the specific error back for a correction, then,
once a small retry budget is spent, answer with a short message so "nothing broken
reaches the screen" and the conversation goes on. In ADK that is an `AgentTool`
or workflow node with its own instruction and `output_schema`, a validating
callback or node, and a retry cap; the fallback message is something an eval case
can assert.

## Prune what the agent reads

The view is not only the session. A coding or research agent also reads its
instruction, its skills' `SKILL.md` and `references/`, and whatever files it
opens while it plans, and it reads far more of them than a person would. Stale
material in that text — a task marker for a ticket closed long ago, an obsolete
spec, a doc that describes last year's flow — is skimmed past by a person, but
an agent can take it as work: it looks the old ticket up, or edits code nobody
asked about. Google's "Agent Distraction" study measured such detours on real
agent traces (task markers that name closed tickets were the proxy) and found
them costing steps, tokens and wait time, and sometimes leading the agent to act
on wrong information.

- **Clean the text an agent reads as you would a hot path.** Resolve or delete
  task markers that point at closed tickets, retire superseded specs, and keep
  the docs a skill links to current. Cleanup once deferred as low value is worth
  doing now.
- **Check before deleting.** A closed ticket does not prove a note is dead:
  confirm with the ticket history and the file history that the intent is gone,
  then delete. A presubmit check or a periodic cleanup pass (a person or an
  agent) can flag references to closed tickets and propose the deletion.
- **In an ADK agent**, the instruction and the skills are what it reads every
  time: `lint_agent.py` reports a task marker with a ticket reference there
  (`AGT088`, info). An eval detour shows up as extra tool calls and tokens with
  nothing in the prompt that asked for them (`/adk:eval-analyze` `diagnosis.md`).

## Large payloads belong in artifacts

A tool that returns a 5 MB document puts it into the history, where every later
call pays for it again. Save it instead and return a reference:

- `await tool_context.save_artifact(filename, types.Part(...))` in the tool,
  returning `{"artifact": filename, "summary": "..."}`;
- `load_artifacts` (`google.adk.tools.load_artifacts_tool`) lets the model pull
  one in when a step needs it;
- `SaveFilesAsArtifactsPlugin` saves files embedded in user messages as
  artifacts, so an upload is not re-sent on every call;
- a skill script's output files become artifacts with
  `SkillToolset(save_output_artifacts=True)` (2.12;
  [skills-and-progressive-disclosure.md](skills-and-progressive-disclosure.md)).

Long-term facts belong in **memory**, reached on demand with `load_memory` or
`preload_memory`, not repeated in the instruction ([state-and-memory.md](state-and-memory.md)).

## Order for the cache

Put what never changes first: the static procedure in `static_instruction`, the
tool declarations, then the per-turn instruction and the history. A context
cache can only reuse an unchanged prefix, so anything per-request near the top
(a timestamp, the user's name) defeats it. The rules, the size floor and how to
measure the hit ratio: [context-caching.md](context-caching.md).

## What the review checks

| Id | Severity | Finding |
|---|---|---|
| `AGT076` | **error** | `EventsCompactionConfig` with a broken bound (`compaction_interval` > 0, `overlap_size` ≥ 0, `token_threshold` > 0, `event_retention_size` ≥ 0), an unknown field, a trigger pair half set, or no trigger pair at all; building the App raises `ValidationError`; validators identical on 2.9.2–2.12; import from `google.adk.apps.app` |
| `AGT077` | info | no `App` sets `events_compaction_config` while some eval case has 6+ invocations or a `conversation_scenario` (discovery and lint); long sessions resend the whole history; consider compaction, and keep the long case as its test |
| `AGT078` | info | a sub-agent of an `LlmAgent` parent (a transfer target) keeps `include_contents='default'`. Children of `SequentialAgent` / `ParallelAgent` / `LoopAgent` are skipped; an `AgentTool` runs in a fresh session and is out of scope; each of its requests carries the whole conversation; set `'none'` if it only needs the handed-over turn, or call it as an `AgentTool` |
| `AGT079` | warn | a bound tool returns a string over 2,000 characters (a literal, `"..." * N`, a dict value, or a module constant); it lands in the history and is resent on every later call; save it as an artifact and return a reference |
| `AGT082` | warn | an `AgentTool(agent=x)` whose `x` (or an agent below it) binds a memory tool; through 2.13.0 it searches a fresh, empty store; info from 2.14.0 and unprobed |
| `AGT088` | info | an instruction, `SKILL.md` or skill reference holding a task marker with a ticket reference (or, in an instruction, a bare marker line); resolve or delete it after checking the ticket and the file history |

## Proving it

Context work is measurable with the efficiency metrics ADK 2.10+ reports on
every run. Take a baseline, change one thing (compaction on, a sub-agent to
`'none'`, a payload to an artifact), and compare with `compare_runs.py`: prompt
tokens per invocation should fall and the pass rate must not
(`/adk:eval-ci` `merge-gates.md` for the budget flags).

---

Sources: Hangfei Lin, "Architecting efficient context-aware multi-agent
framework for production", Google Developers Blog, 2025-12-04,
https://developers.googleblog.com/architecting-efficient-context-aware-multi-agent-framework-for-production/
(the compiled view, the three principles, the anti-patterns; paraphrased).
Google A2UI team with Atai Barkai (CopilotKit), "Build Generative UI Apps with
A2UI & CopilotKit Agents", Google Developers Blog, 2026-10-29,
https://developers.googleblog.com/build-generative-ui-apps-with-a2ui-copilotkit-agents/
(the UI sub-agent, client-side validation, retry then fallback; paraphrased, one
phrase quoted). Sam Saccone and Madhuri Garikapati, "Agent Distraction", Google
Developers Blog, 2026-11-06, https://developers.googleblog.com/agent-distraction/
(stale material as a source of detours, the closed-ticket proxy, presubmit checks
and verified cleanup; paraphrased, no figures reproduced). AgentTool memory:
`tools/agent_tool.py` on 2.9.2, 2.13.0 and 2.14.0 (`4e0ac64e3`, `12c7bed76`), the
sub-runner's memory measured end to end on 2.13.0 and 2.14.0; the child-runner close
(`73cfd62ed`) and aliases (`90d352bdf`) read at main `287c0b0e6`, both in 2.15.0; compaction counting
tool outputs `a72a8ed` (2.14.0 CHANGELOG).
`adk-python: apps/_configs.py` (`EventsCompactionConfig`, its bounds and
pairing validator), `apps/compaction.py` (`_ensure_compaction_summarizer`),
`agents/llm_agent.py` (`include_contents`), `flows/llm_flows/context/_contents.py`
(the `'none'` branch), `tools/agent_tool.py` (the fresh session and state copy),
`plugins/context_filter_plugin.py`, `plugins/save_files_as_artifacts_plugin.py`,
`tools/load_artifacts_tool.py`, `flows/llm_flows/single_flow.py`
(`_create_request_processors`); bounds,
pairing and imports measured on the installed 2.9.2 and 2.12.0 wheels.
`adk-docs: docs/context/index.md`, `docs/agents/llm-agents.md`. Routed-instruction trimming: `plugins/context_filter_plugin.py` at tag `v2.15.1` (`347dca6b2`). Token count: `apps/compaction.py` `_latest_prompt_token_count` at main `a7a1f24f5` (`9f0ed1f83`, in 2.16.0, not in `v2.15.1`); the JSON round trip probed with google-genai 2.34.0. Empty `'none'` contents: `flows/llm_flows/context/_contents.py` `_get_current_turn_contents` run on 2.16.1 (an empty list) and main `ca937f769` (`055991835`, the user's message), helper level, not end to end.
