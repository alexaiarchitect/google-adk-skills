# State, memory and what actually persists

## Four scopes

| Prefix | Scope | Persists |
|---|---|---|
| *(none)* | this session | only with a persistent session service |
| `user:` | this user, across sessions of the same app | yes |
| `app:` | the whole app, all users | yes |
| `temp:` | this invocation only, shared with sub-agents | never |

`app:` and `user:` are keyed on the app name, which is why an eval case whose
`session_input.app_name` differs from production reads and writes a different
scope. `VertexAiSessionService(agent_engine_id=...)` is the exception: it drops
`app_name`, so apps sharing one engine share sessions, `app:` state and each
user's `user:` state. 2.17.0 (`678d88749`) logs a warning once when
it sees a second app name; 2.16.1 says nothing. Give each app, and the
eval runs, an engine of its own.

**Session services in 2.14.0.** `VertexAiSessionService.create_session` accepts
only `display_name`, `ttl`, `expire_time` and `labels` (camelCase too) as extra
options; anything else raises before any network call (`968cd86`, breaking):
`ValueError: Unsupported create_session option(s): 'http_options'. Supported
options are: ...` (HTTP 400 through `adk api_server`), and `ttl` with
`expire_time` is refused. `FirestoreSessionService` writes JSON-string payloads
from 2.14.0 that 2.13.0 cannot read (`0894c03`): a rollback after sessions were
written on 2.14.0 strands them, so roll forward or migrate. Thought parts are
kept out of memory (`de34d8d` and siblings). Through 2.16.1 an `app:` or `user:`
value Firestore cannot store natively (a date, UUID, `Decimal`, `Enum`, a
pydantic model) fails `create_session` or `append_event` with a `TypeError`;
2.17.0 (`8ae0d4e42`) stores its JSON form, so a date reads back as a string.

**New in 2.15.0 (`802db43ab`).** Through 2.14.1,
`DatabaseSessionService` and `RedisSessionService` can lose an `app:` or `user:`
write when two sessions of the same app or user write at once: each saves its own
copy of the shared row and the last one wins. 2.15.0 serialises those writes
(`6b2d45523`: row locks on PostgreSQL and MySQL, a watched transaction on Redis),
isolates what `InMemorySessionService.append_event` stores (`a0339b776`), and
gives SQLite a 30 s busy timeout (`d09599e48`). While you run 2.14.x, keep
counters and lists that many sessions update out of `app:`/`user:` state (a table
your tool owns), and do not read a lost key in a concurrent load test as an agent
bug. The adk-docs session page now scopes `DatabaseSessionService`'s two-tier
locking (in-process plus database) to Python (`71d96088c`).

**Stateful code executors (2.17.0, `91ee804d2`).** Through
2.16.1 a stateful executor's execution id is the session id alone, or whatever id
is already stored in state: two users whose sessions are both called `s1` get the
same one (measured) and so the same runtime, variables included. Use unique
session ids. Main derives the id from app, user and session, so after the upgrade
an open session starts with a new runtime.

## Write through the framework

```python
# right
tool_context.state["last_claim_id"] = claim_id     # inside a tool
ctx.state["last_claim_id"] = claim_id              # inside a callback or node

# wrong
session.state["last_claim_id"] = claim_id          # on a session from a service
```

The direct write is not recorded as an event, so it is not persisted, not part of
the history, and not replayed. It works in a demo and disappears in production —
which is why the review rules flag it as an error rather than a style note.

## State in eval cases

Two hooks make state testable:

- `session_input.state` pre-loads state, so a case can start from a condition
  instead of talking the agent into one.
- `final_session_state` *looks* like it asserts what the state should be at the
  end. It does not: the field is declared on `EvalCase` and no evaluator through
  ADK 2.13 reads it, so a case that relies on it asserts nothing. Do not use it as a
  gate.

So pre-loading state turns "does the agent remember?" into a deterministic
setup, which is far more stable than relying on the model's attention. Asserting
the result needs something the run can observe: a later tool call whose arguments
could only have come from the stored value, or a rubric over the transcript. If a
constraint matters, write it into state when it is first stated, read it from
there, and let the tool call that uses it be the assertion.

## Long-running agents: the step lives in state, not in the chat

An agent that pauses for days — waiting for a receipt, a manager's approval —
cannot rely on re-reading its history to know where it is: the history grows,
costs tokens on every resume, and after an idle gap the model may "remember" a
step that never happened. Keep the workflow's position as **explicit state**:

```python
class ClaimStep:                      # plain strings survive every session service
    START = "start"
    RECEIPT_REQUESTED = "receipt_requested"
    RECEIPT_VALIDATED = "receipt_validated"
    SUBMITTED = "submitted"

def init_claim_state(callback_context):            # before_agent_callback
    callback_context.state.setdefault("claim_step", ClaimStep.START)
    callback_context.state.setdefault("claim", {})
    callback_context.state.setdefault("pending_signals", [])

def request_receipt(claim_id: str, amount_usd: float, tool_context) -> dict:
    tool_context.state["claim"] = {"claim_id": claim_id, "amount_usd": amount_usd}
    tool_context.state["claim_step"] = ClaimStep.RECEIPT_REQUESTED
    tool_context.state["pending_signals"] = ["receipt_uploaded"]
    return {"status": "waiting", "claim_id": claim_id}

claims_agent = LlmAgent(
    name="claims_agent",
    instruction=("Current step: {claim_step}. Claim: {claim}. "
                 "Waiting for: {pending_signals}. Never skip a step whose signal "
                 "is still pending. Reviewer note: {reviewer_note?}"),
    tools=[request_receipt, submit_claim],
    before_agent_callback=init_claim_state,
)
```

- **Placeholders are filled from state on every turn.** `{claim_step}` raises
  `KeyError: Context variable not found` when the key is absent; `{key?}` renders
  an empty string instead. Placeholders work in a string `instruction`, not in
  one built by a function. `/adk:agent-review` flags a required placeholder that
  nothing writes or seeds (`AGT080`).
- **Initialise in `before_agent_callback`.** Writes through `callback_context.state`
  become the event's `state_delta`, so the first turn never hits a missing key.
- **Tools are the checkpoints.** Each tool that completes a step writes the next
  step through `tool_context.state`; the event that records the call records the
  state change with it.
- **Resume from outside with a `state_delta`.** A webhook handler (the receipt was
  uploaded) calls `runner.run_async(user_id=..., session_id=..., new_message=...,
  state_delta={"claim_step": "receipt_validated", "pending_signals": []})`; the
  delta is applied before the model sees the turn.
- **Persist the session.** `DatabaseSessionService("sqlite+aiosqlite:///sessions.db")`
  locally, a managed database or the Vertex AI session service in production;
  with `InMemorySessionService` the step dies with the process.
- **Seed it by hand.** On 2.13+ `adk web` seeds every explicitly created session
  from `<agents_dir>/<app>/initial_state.json` (the caller's keys win);
  `adk run --state_file` (2.12+) does the same in the terminal.

**A session outlives its process.** A long-running agent's session stays open
between prompts and does work only when a prompt arrives, so it is hosted unlike a
web request: a process kept per session holds resources while it waits, and one
suspended or scaled away when idle loses whatever it kept in memory. State that
must survive that belongs in the session service (state and events), never in a
module global or a tool's attributes. Before choosing where sessions live, measure
the prompt rate rather than guess it: prompts per hour from the gateway logs over
a week, the busiest hour first.

**Session writes, new in 2.15.0.**
`BufferedSessionService` (`google.adk.sessions`, experimental, `e1deb17f5`) wraps
another service, returns from `append_event` at once and writes the events in
the background, in order per session; a failed write surfaces as
`SessionPersistenceError` (`google.adk.errors`) on that session's next
`append_event`, `flush_session` or `delete_session`, so an event the caller
thinks is stored may not be yet. `BaseSessionService.append_events` (`f4fab7885`)
writes a batch, which the buffered service uses, and `get_session` keeps events
appended out of timestamp order instead of dropping them (`b7c9c40f8`). Through
2.14.1 `BufferedSessionService`, `append_events` and `SessionPersistenceError` are
absent (measured). Through 2.16.1 a `single_turn` `LlmAgent` running as a
workflow node over a buffered `DatabaseSessionService` makes the next write look
stale, so the node's and the workflow's later events are lost; 2.17.0 fixes it
(`42151c7d1`, cherry-picked as `4f5da8aa8`). Keep such workflows off the buffered
service on 2.16.1 and older.

Testing it needs no waiting: seed `session_input.state` at the gate or at a later
step and assert what the agent does next — `/adk:eval-create`
`case-taxonomy.md`, "Simulating time with state".

## Memory versus state

State is the current conversation's data. **Memory** is recall across sessions,
reached through `load_memory` / `preload_memory` tools, `ctx.search_memory()`, or
`add_session_to_memory()` in a callback. Services: `InMemoryMemoryService` for
development, `VertexAiMemoryBankService` or `VertexAiRagMemoryService` for
production.

Evaluating memory needs a persistent service and a stable `user_id` across the
cases that share it, or nothing is there to recall.

## Artifacts

`save_artifact` / `load_artifact`, versioned per session, scoped by app name like
everything else. `load_artifacts` brings them into context.
2.16.0 (`90c839560`) changes two details. Images from one
`BuiltInCodeExecutor` response that would share a name are saved as separate
artifacts (`chart.png`, `chart_1.png`, ...) instead of versions of one
(`3b4c72e99`), so a case that loads a chart by version number can differ. And
`GcsArtifactService` and `FsspecArtifactService` keep a URI-backed artifact's
`FileData.display_name` (metadata key `adkDisplayName`; `6700fc9cc`), which
2.15.1 loses on reload.

## Context growth

Long conversations grow the context until quality degrades. `App` takes an
`EventsCompactionConfig` (compaction interval, token threshold, retention and
overlap) and a `ContextCacheConfig`. Both only apply when an `App` is exported —
another reason to export one. The config's bounds and pairing rules, filtering
instead of summarising, `include_contents`, and keeping large payloads in
artifacts rather than history: [context-engineering.md](context-engineering.md).

---

Sources: `adk-python: apps/_configs.py`, `sessions/`, `memory/`,
`sessions/state.py` (`setdefault`), `sessions/database_session_service.py`,
`runners.py` (`run_async(..., state_delta=...)`),
`flows/llm_flows/prompt/_instructions_utils.py` (the `{key}` / `{key?}` rule and
the `KeyError`), `cli/dev_server.py` (`initial_state.json`, `3c8c63e`, in
`v2.13.0`), `tools/tool_context.py`, `evaluation/eval_case.py`, at `12c7bed76`;
`adk-docs: docs/sessions/state.md`, `docs/sessions/memory.md`,
`docs/artifacts/index.md`; artifact names and display names: `flows/llm_flows/extensions/_code_execution.py` (`3b4c72e99`), `artifacts/gcs_artifact_service.py` and `integrations/fsspec/_fsspec_artifact_service.py` (`6700fc9cc`) at main `a7a1f24f5`, both in 2.16.0, neither in `v2.15.1`. The compiled-view framing behind the context section
is from Hangfei Lin, "Architecting efficient context-aware multi-agent framework
for production", Google Developers Blog, 2025-12-04,
https://developers.googleblog.com/architecting-efficient-context-aware-multi-agent-framework-for-production/.
The long-running pattern — the step machine in state, placeholders, tools as
checkpoints, callback initialisation, webhook resume with a `state_delta`,
`DatabaseSessionService` — is paraphrased from Shubham Saboo and Eric Dong,
"Build Long-running AI agents that pause, resume, and never lose context with
ADK", Google Developers Blog, 2026-05-12,
https://developers.googleblog.com/build-long-running-ai-agents-that-pause-resume-and-never-lose-context-with-adk/
(its onboarding example retold as an expense claim).
The session-hosting paragraph (an open session waits between prompts; process
memory does not survive suspension; measure prompts per hour from gateway logs for
a week, busiest hour first) is paraphrased from Drake Williams and Ivan Nardini,
"Agents are sessions, not requests: size GKE node pools for AI agent sessions",
Google Developers Blog, 2026-11-16,
https://developers.googleblog.com/agents-are-sessions-not-requests-size-gke-node-pools-for-ai-agent-sessions/
(no ADK content; credited for the measurement advice; no figures reproduced).
Buffered writes: `sessions/_buffered_session_service.py`,
`sessions/base_session_service.py`, `errors/` and `features/_feature_registry.py`
(`BUFFERED_SESSION_SERVICE`) at main `13b6ae89c` (`e1deb17f5`, `f4fab7885`,
`b7c9c40f8`, all in tag `v2.15.0`, `802db43ab`).
Concurrent `app:`/`user:` writes: `sessions/database_session_service.py` and
`integrations/redis/` at main `175682204` (`6b2d45523`), in 2.15.0
with `a0339b776` and `d09599e48`; adk-docs `docs/sessions/session/index.md` at `416a74dbd`
(`71d96088c`: the two-tier locking described as Python-only). `sessions/vertex_ai_session_service.py` (the
`ValueError` measured on 2.14.0, `968cd86`; one engine for every app name measured on 2.16.0 and main `edf3caa80`, `678d88749`; still absent from `v2.16.1`, in `v2.17.0`); `integrations/firestore/firestore_session_service.py` (`8ae0d4e42`) and `sessions/_session_write_buffer.py`, `workflow/_llm_agent_wrapper.py` (`42151c7d1`) at main `328df69ee`, read only, all in tag `v2.17.0` (`42151c7d1` as the cherry-pick `4f5da8aa8`); `flows/llm_flows/extensions/_code_execution.py` (`_get_or_set_execution_id`, both, `91ee804d2`); Firestore payloads `0894c03` from the
2.14.0 CHANGELOG.
