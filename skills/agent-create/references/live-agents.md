# Live agents: tools that keep talking

A text agent can make the user wait; a voice agent cannot. Under `run_live`, a
tool that blocks for ten seconds is ten seconds of silence, and an instruction
("tell the user you are working on it") does not help, because the model's turn
is stalled until the function response arrives. The fix is in the tool's shape,
not the prompt. This page covers that shape, what it needs from the agent, and
why the evals of a live agent have to run live.

## Live models and the two architectures

Both architectures run under `Runner.run_live()`; switching changes only `model`.

| Architecture | `model=` | Notes |
|---|---|---|
| speech-to-speech (native audio) | `gemini-3.8-live` (GA, AI Studio and Agent Platform) | non-blocking tools and `response_scheduling` supported |
| | `gemini-3.8-live-extended-thinking` (AI Studio, GA) | ADK 2.10+, every tool `behavior = NON_BLOCKING`, `response_scheduling` unset; watch `event.interaction_status` (`IN_PROGRESS`/`IDLE`) instead of `turn_complete` |
| | `gemini-3.1-flash-live-preview` (AI Studio) | no non-blocking tools |
| | `gemini-live-2.5-flash-native-audio` (Agent Platform) / `gemini-2.5-flash-native-audio-preview-12-2025` (AI Studio) | `LlmAgent.DEFAULT_LIVE_MODEL` |
| cascade | `CascadeLive(model="gemini-3.8-flash", stt=GeminiSTT(), tts=GeminiTTS(speech_config="Kore"))` from `google.adk.live` | 2.13.0+, experimental (`CASCADE_LIVE`); any text model; also runs text-only under `run_async` |

The `global` location does not serve Live models. Gemini 4 Live ids take the
Gemini 3 Live path from 2.16.1 (`3e4a6a732`; the Gemini 2.5 path before). The
model policy (`/adk:agent-review` `model-policy.md`) applies to these ids too.

## Three tool shapes

| The wait | Shape | How |
|---|---|---|
| under a second | blocking (default) | a plain `return` |
| long, nothing to say | non-blocking | `return`-once tool plus `response_scheduling` or `behavior` |
| long, worth narrating | streaming | an `async def` that `yield`s |

Google's voice-agent guide puts the rule in one line: "If the wait has a story,
stream it."

### Streaming tools

```python
import asyncio
from typing import AsyncGenerator

_running: set[str] = set()   # single-flight latch; use a real store in production

async def build_claims_report(cost_centre: str) -> AsyncGenerator[str, None]:
    """Build the monthly claims report for a cost centre.

    Call this ONCE; it pushes its own updates. Do not call it again to poll.
    """
    if cost_centre in _running:
        yield "DONE: already running; wait for the result."
        return
    _running.add(cost_centre)
    try:
        yield "PROGRESS: reading this month's claims"
        rows = await fetch_claims(cost_centre)
        yield "PROGRESS: totalling by category"
        yield f"DONE: {summarise(rows)}"
    finally:
        _running.discard(cost_centre)


def stop_streaming(function_name: str):
    """Stop a running streaming tool.

    Args:
      function_name: The name of the streaming function to stop.
    """


root_agent = Agent(name="claims_voice", model="gemini-3.8-live",
                   instruction=INSTRUCTION,
                   tools=[build_claims_report, FunctionTool(stop_streaming)])
```

- Under `run_live`, ADK marks every async-generator tool `NON_BLOCKING`, sends
  the model an immediate acknowledgement, and turns each `yield` into a partial
  function response the model can paraphrase. Prefixes such as `PROGRESS:` and
  `DONE:` tell it which update is final.
- **Single flight.** Models re-invoke tools. Say "call this ONCE" in the
  docstring and back it with a latch or an idempotency key, as above.
- **`stop_streaming`** is reserved: ADK intercepts it by name, cancels the
  generator's task and raises `asyncio.CancelledError` inside it, so put cleanup
  in `finally`. Without it the user cannot cancel ("never mind").
- **Barge-in does not cancel tools.** An interruption stops the model's audio
  and emits an event with `interrupted=True` (stop playback client-side), but a
  running streaming or background tool keeps going and its result still lands.
  Only `stop_streaming` stops it.
- **Video:** an `input_stream: LiveRequestQueue` parameter makes ADK feed the
  user's realtime input into the tool.

### Non-blocking `return`-once tools

```python
claims_tool = FunctionTool(export_claims)
claims_tool.response_scheduling = types.FunctionResponseScheduling.WHEN_IDLE
# or, 2.10+: claims_tool.behavior = types.Behavior.NON_BLOCKING  (takes precedence)
```

| `response_scheduling` | The result... | Use for |
|---|---|---|
| `WHEN_IDLE` | waits until the model and the user pause | reports, lookups — the usual choice |
| `INTERRUPT` | cuts into the current speech | failures, alarms |
| `SILENT` | enters context without an announcement | background facts for later turns |

A return-once tool gives the model nothing until it finishes, so the agent often
says nothing at the start; a single-`yield` generator gets the immediate
acknowledgement instead. Scheduling and shape are independent: set on a
streaming tool, `response_scheduling` applies to every update, and from 2.8 a
streaming tool can schedule each update itself by yielding
`types.FunctionResponse(response={...}, scheduling=types.FunctionResponseScheduling.SILENT)`.
`response_scheduling` dates from 2.4 and support is per model (table above).

**Version notes.** `behavior` on `FunctionTool` is 2.10+ (absent on 2.9.2);
`event.interaction_status` and per-update scheduling are 2.8+; `CascadeLive`
is 2.13.0+. Pin `google-adk>=2.10` for a live agent that uses either
non-blocking form.

## Streaming tools off the live path (`AGT081`)

The `NON_BLOCKING` marking happens only when the invocation has a live request
queue, that is only under `run_live`. `adk run`, `adk eval` without
`live_model_config`, `AgentEvaluator` without it, and the text mode of `adk web`
all use `run_async`, where an async-generator tool is run once as an ordinary
function (measured, fake model):

| Version | Two-`yield` tool under `run_async` |
|---|---|
| 2.12.0, 2.13.0 | the run aborts: `DynamicNodeFailError` from `ValueError: Output already set. A node can produce at most one output.` A one-`yield` tool returns that value. |
| 2.9.2 | silent: the response is the generator object's repr, the body never runs, the model answers without the data |
| either | a tool with `input_stream: LiveRequestQueue` raises `TypeError: ... missing 1 required positional argument: 'input_stream'` |

`lint_agent.py` reports `AGT081`: a **warn** when an async-generator tool sits on
an agent whose model is not live (no `live`/`native-audio` in the id, no
`CascadeLive(...)`), and an **info** when the agent is live but its eval configs
have no `live_model_config`, so every eval runs the tool off the path it was
written for.

## Evaluating a live agent

- Put `live_model_config` in the eval config (`/adk:eval-simulation`
  `user-simulation.md`): it makes the eval drive `run_live`, the only way the
  streaming and scheduling behaviour above is exercised.
- Grade **order and restraint**, not update counts: an acknowledgement before
  results, the final figures matching the `DONE` update, no second call to a
  single-flight tool (`rubric_based_tool_use_quality_v1`, threshold 1.0), and
  `stop_streaming` called when the user cancels.
- Unit-test the generator itself with plain `async for`: the latch, the
  `finally` cleanup on `CancelledError`, and the `DONE` payload need no model.
- A cascade agent can also be evaluated cheaply in text: under `run_async` it
  uses its inner model directly — but its streaming tools are then off the live
  path, with the consequences in the table.
- A transcript misses what a caller hears (Chaudhary, below): keep time-aligned
  recordings, score simulated calls on turn-taking, correct state-changing
  actions (a trajectory case), pronunciation and video quality, and send calls
  with repeated interruptions to a person. After a barge-in only what the user
  heard counts as said; a case that interrupts and asks about the cut-off part
  tests that.

## A worked example: `adk-voice-agent`

The `adk-recipes` voice agent (`core/python/adk-voice-agent`, pinned to
`google-adk>=2.13.0,<2.14.0`) is a Gemini Live agent that hands coding work to
background threads, and it applies this page end to end. Its slow tools return a
pending status at once, finish in the background and deliver the result with
`WHEN_IDLE` at the user's next pause; a lookup still running after 8 s yields one
short status line, and each milestone is announced exactly once. Voice mode is a
per-user setting: native audio on one Live model (with session resumption and
context-window compression) or `CascadeLive` (speech-to-text, a text model,
text-to-speech), pinned per session by a plugin that sets the `RunConfig`. In
cascaded mode the non-blocking tools become plain twins that return at once and
feed updates back as text turns, at some first-audio latency and a resent history
each turn. Its eval suites: `/adk:eval-simulation` `user-simulation.md`.

### New in 2.14.0

`CascadeLive` starts reasoning when the history it is handed ends with a user
turn (`e4a824f24`), which is the case when it runs as a workflow node or right
after a transfer; through 2.13.0 it waits for new input there, so send it a user
turn to make it answer. It also drops saved audio and `artifact://` live blobs
from the history it replays to its reasoning model, keeping the transcriptions
(`50ab3b5e9`); through 2.13.0 a resumed cascade session that had saved live blobs
(`save_live_blob`) failed every turn with `CASCADE_TURN_FAILED`, so leave blob
saving off for cascade agents you resume on 2.13.0. The `/run_live` WebSocket now
closes with code **1007** on a malformed client frame and **1000** when the run
ends (`3b227d6`); a client or test that treated any close as an error, or waited
for a different code, needs updating. Live usage reports reach `token_usage_v1`
(`8cd3b12c8`, `/adk:eval-criteria` `metric-catalog.md`). With `save_live_blob=True`
2.14.0 also saves the image frames the user sends (camera or screen share) as an
`application/zip` artifact per turn plus a `file_data` reference (`3cd8742`);
2.13.0 saves audio only, so size the artifact store and treat the frames as user
data (2.14.1 adds only `87e53990a`, a tracing fix).

### New in 2.15.0 (`802db43ab`)

On a barge-in with `save_live_blob=True`, 2.15.0 yields `interrupted` before saving
the model's cached audio (`907414b7e`); through 2.14.1 the save comes first, and
with a network artifact store such as `GcsArtifactService` each save is an
upload, so a client keeps playing queued audio over the user. `turn_complete`
still follows the saved audio. A barge-in latency case run on 2.14.0 with blob
saving on measures the store, not the agent.

Every live function call runs in its own background task (`e5dd820da`):
`behavior` and `response_scheduling` go only on the declaration, responses are
yielded one event per call in the order they finish, a raising live tool answers
with an error response instead of ending the run, and at a normal end running
non-streaming calls get up to 10 s. Finished responses are yielded before a
connection error is re-raised (`1a0ddabf1`). Code that called the internal
helper gets `DeprecationWarning: handle_function_calls_live is deprecated:
run_live no longer uses it, there is no replacement outside run_live, and it
will be removed in a future version.` A live eval that asserted response order
should assert the set of responses instead.

### New in 2.17.0 (`edf3caa80`): context updates

Through 2.16.1 a live session sends its instruction and tools once, when the
connection opens, so a state change never reaches them. 2.17.0 rebuilds both when
session state changes or a model turn ends and sends what changed on the open
connection (`11def2b3a`; on by default, `RunConfig(enable_live_context_updates=False)`
turns it off). Gemini takes such updates only on 3.x Live models; on others ADK
logs a warning and the model keeps what it started with. A toolset whose tools
depend on state needs `disable_invocation_cache=True`, an agent with
`static_instruction` still gets its `instruction` only once, and the first update
drops what a code executor added at connect. A live case that unlocks a tool
mid-call (verify the caller, then read the balance) can therefore pass on 2.17.0
and fail on 2.16.1: there, bind both tools and let the second check the state.

---

Sources: `adk-python: flows/llm_flows/tools/_agent_tools.py`
(`mark_live_async_tools_non_blocking`, called only with a live request queue),
`tools/function_tool.py` (`_should_run_generator_as_node`, `behavior`),
`agents/context.py` (the single-output `ValueError`), `live/` (`CascadeLive`),
`evaluation/evaluation_generator.py` (`run_live` under `live_model_config`), read
in the 2.13.0 wheel; the `run_async` behaviour measured on 2.9.2 and 2.13.0 with
a fake model (the generator-as-node path first shipped in 2.12.0, `0ee891a53`).
`adk-docs: docs/live/tools.md`, `docs/live/models.md`, `docs/live/events.md`,
`docs/live/architectures/{index,cascade}.md` at `49c928f1e`. Streaming tools,
the docstring and latch, `stop_streaming`, barge-in, scheduling modes and the
2.8/2.10 notes are paraphrased from Allen and Sato, "Step by Step guide: Build a
Voice Agent That Never Goes Silent using ADK", Google Developers Blog,
2026-10-19,
https://developers.googleblog.com/step-by-step-guide-build-a-voice-agent-that-never-goes-silent-using-adk/
(the one quoted line is theirs). `live/` (`e4a824f24`, `50ab3b5e9`) and the
`/run_live` close codes (`3b227d6`) in 2.14.0; `live/_live_llm_flow.py` (`907414b7e`)
and `flows/llm_flows/tools/_live_caller.py`, `_functions.py` (`e5dd820da`,
`1a0ddabf1`) read at main `287c0b0e6`, all in tag `v2.15.0`; context updates: `docs/guides/live/context_updates/index.md` and `live/_context_updater.py` at main `edf3caa80`, in tag `v2.17.0` (`11def2b3a`; read, the `RunConfig` field checked on both, no live session run); image frames: `adk-docs:
docs/live/configuration.md` (`b8958e47d`). Worked example: `adk-recipes`
`core/python/adk-voice-agent/{README.md,AGENTS.md,docs/architecture.md}` at
`584a7e634` (Apache-2.0; described, not copied). Gemini 4 Live: `utils/model_name_utils.py` `_is_gemini_3_x_live` run on 2.16.0 (false) and 2.16.1 (true). Live evaluation: Kartik Chaudhary, "Build production-grade voice and video agents with Gemini with this reference architecture", Google Cloud Blog, 2026-12-12, https://cloud.google.com/blog/topics/consulting/a-reference-architecture-for-live-multimodal-agents/ (no ADK content; paraphrased, no phrase quoted, no figures reproduced).
