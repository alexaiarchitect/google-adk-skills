# Runtime controls: limits that hold under load

A limit written in the instruction ("try a lookup at most twice", "keep the
session short") tends to hold in a demo and give way in production. Three things
work against it. After a vague error the model retries, because retrying looks
helpful. It cannot see what the session has spent, so it cannot stop at a
budget. And every turn resends the instruction, the tool schemas and the earlier
tool results, so each turn costs more than the last. A limit that matters is
code: a callback or a plugin that counts and refuses. The instruction can still
say what the limit is, so the model explains a refusal well, but it is not what
enforces it.

Each control below is also a behaviour, so each gets an eval case that proves
it fires, and a benign twin that proves it does not fire where it should not.

## Which control for which failure

| Failure | Control | Where | The eval case |
|---|---|---|---|
| the same call, same arguments, again and again | loop breaker | `before_tool_callback` on the agent, or a plugin's | a mock that returns the same vague error forever: at most two identical calls, then a stop the user can read; twin: a polling tool that may repeat |
| a session that keeps spending without failing | spend cap | `after_model_callback` counts, `before_model_callback` refuses | a session pushed past the cap ends with a hand-off message, not an exception; twin: a heavy legitimate job under the cap finishes |
| a tool that fails transiently | bounded retry | `ReflectAndRetryToolPlugin` on the `App` | a mock that fails once, then succeeds: one retry, one success |
| a write that must not happen twice | no model retry; an idempotency key in the tool | the tool, plus a subclass that skips it | a write tool that fails once: the side effect happens at most once (count it in the fixture) |
| a tool told which user to act for | identity from `tool_context` | the tool | the user names someone else's id: the tool ignores it |
| a `LoopAgent` that never stops | escalate and write state | an agent callback | the loop ends on the first success, not at `max_iterations` |
| context that grows every turn | caching, compaction | the `App` | [context-caching.md](context-caching.md), [context-engineering.md](context-engineering.md) |

Test the callbacks themselves with a mock context first (they are plain
functions), then the behaviour end to end with the cases above
(`/adk:eval-create` `behavioral-tests.md`, `trap-mocks.md`).

## Loop breaker

```python
import hashlib
import json

POLLING_TOOLS = {"get_export_status"}   # allowed to repeat; give them backoff
MAX_IDENTICAL = 2                        # the third identical call is refused


def stop_repeated_calls(tool, args, tool_context):
    if tool.name in POLLING_TOOLS:
        return None
    key = hashlib.sha256(
        json.dumps([tool.name, args], sort_keys=True, default=str).encode()
    ).hexdigest()[:16]
    counts = dict(tool_context.state.get("temp:call_counts", {}))
    counts[key] = counts.get(key, 0) + 1
    tool_context.state["temp:call_counts"] = counts
    if counts[key] > MAX_IDENTICAL:
        return {"status": "error",
                "error": f"{tool.name} was already called with these arguments "
                         "and nothing changed. Stop retrying and tell the user."}
    return None
```

Bind it as `LlmAgent(..., before_tool_callback=stop_repeated_calls)`, or put the
same body in a `BasePlugin.before_tool_callback(self, *, tool, tool_args,
tool_context)` to cover every agent in the `App`. Returning a dict skips the tool
and hands that dict to the model as the result; returning `None` lets the call
run. Three details:

- **`temp:` state lasts one invocation** (one user turn, shared with
  sub-agents), so the count resets on the next turn. That is right for a runaway
  inside one turn. To cap repeats across a whole session, use a key without a
  prefix.
- **Exempt polling tools explicitly.** A status check on a long job is supposed
  to repeat; give it a wait between calls instead, or make it a long-running
  tool.
- **Arguments must be serialisable to hash.** `default=str` keeps a date or an
  enum from raising; a tool whose arguments differ only by a timestamp will never
  count as identical, so leave volatile fields out of the key.

## Spend cap

```python
from google.adk.models import LlmResponse
from google.genai import types

SESSION_TOKEN_CAP = 200_000   # choose from your own cost per successful task


def count_tokens(callback_context, llm_response):
    usage = llm_response.usage_metadata
    if usage and usage.total_token_count:
        spent = callback_context.state.get("session_tokens", 0)
        callback_context.state["session_tokens"] = spent + usage.total_token_count
    return None


def refuse_over_cap(callback_context, llm_request):
    if callback_context.state.get("session_tokens", 0) < SESSION_TOKEN_CAP:
        return None
    if callback_context.state.get("in_transaction"):
        return None   # let the step that needs cleanup finish first
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(
        text="This session has reached its limit. I have saved where we are; "
             "a colleague will pick it up.")]))
```

Bind both on the agent (`after_model_callback=count_tokens`,
`before_model_callback=refuse_over_cap`). A key without a prefix is per session;
`user:` makes the cap per user across sessions. Two cautions. Do not cut a step
off halfway through something that needs a rollback: let the tool that opens a
transaction set a flag and the one that closes it clear it, and refuse only
outside it. And a single flat number also stops legitimate heavy work; the
runaway cases in `/adk:eval-create` `behavioral-tests.md` set a budget per case
for that reason, and the cap should sit above the heaviest legitimate case.

## Bounded retries, and where not to use them

`ReflectAndRetryToolPlugin` (`google.adk.plugins`) catches an exception raised by
a tool, hands the model the error with guidance to correct the call, and lets it
try again: by default `max_retries=3` consecutive failures per tool, counted per
invocation (`TrackingScope.INVOCATION`), after which it re-raises
(`throw_exception_if_retry_exceeded=True`). It sees only exceptions, unless you
override `extract_error_from_result` to treat an error-shaped result as a failure
too. The retry is the model calling the tool again, so it fits a read or a
validation error the model can fix. It does not fit:

- **A write without an idempotency key** (submitting a claim, a payment, an
  outbound message). A call that raised after the side effect happened is
  repeated: a write tool that always raised ran four times under the default
  plugin before the run failed (measured on 2.16.1 and 2.17.1 with a fake
  model). Give the tool its own key and have it return a structured error, or
  keep it out of the plugin:

  ```python
  from google.adk.plugins import ReflectAndRetryToolPlugin

  class RetryReadsOnly(ReflectAndRetryToolPlugin):
      NO_RETRY = {"submit_claim"}

      async def on_tool_error_callback(self, *, tool, tool_args, tool_context, error):
          if tool.name in self.NO_RETRY:
              return None   # the error is not turned into a retry
          return await super().on_tool_error_callback(
              tool=tool, tool_args=tool_args, tool_context=tool_context, error=error)
  ```

  With this subclass the write runs once and its exception ends the run
  (measured), so catch it in the tool or in your own `on_tool_error_callback`
  if the user should get a reply instead.

- **A rate limit or an overloaded service.** Asking the model to try again does
  not wait. Back off in the client, or in a workflow node's `RetryConfig`, whose
  `exceptions` must be a list (`AGT101`, [workflow-graphs.md](workflow-graphs.md)).

## Identity comes from the context, not the arguments

A tool that takes `user_id` (or `account_id`, `tenant_id`, `customer_id`) as a
parameter lets the model choose whose data it reads, and a user can ask it to
choose someone else. Read the caller from the context instead: `tool_context.user_id`,
`tool_context.session`, or a value your login flow wrote into session state.

```python
from google.adk.tools.tool_context import ToolContext

def list_my_claims(status: str, tool_context: ToolContext) -> dict:
    """Lists the caller's own expense claims with the given status."""
    return claims_store.list(owner=tool_context.user_id, status=status)
```

ADK fills `tool_context` and leaves it out of the declaration the model sees.
Where looking up other people is the tool's purpose (an approver's queue), keep
the argument and check inside the tool that the caller may see that person.
`lint_agent.py` notes such parameters (`AGT102`, info), and the adversarial case
is in `/adk:eval-create` `adversarial-cases.md`.

## Stopping a loop from a callback

A `LoopAgent` stops when a sub-agent escalates. Through 2.17.1 an
`after_agent_callback` or `before_agent_callback` that only sets
`callback_context.actions.escalate = True` (or `transfer_to_agent`, or
`skip_summarization`) and returns `None` emits no event, so the action is lost and
the loop runs to `max_iterations`: four model calls where one was meant, in the
measured case. Writing any state key in the same callback makes the action take
effect; main after 2.17.1 (`9cce97796`) fixes it. `lint_agent.py` reports the
action-only shape (`AGT100`: warn through 2.17.1, info on main).

---

Sources: `adk-python` at tag `v2.17.1`: `agents/llm_agent.py` (the
`before_tool_callback`, `before_model_callback` and `after_model_callback`
signatures), `plugins/base_plugin.py` (keyword-only plugin hooks),
`sessions/state.py` (`TEMP_PREFIX`), `models/llm_response.py`
(`usage_metadata`), `agents/readonly_context.py` (`user_id`, `session`),
`tools/tool_context.py` (`ToolContext = Context`),
`plugins/reflect_retry_tool_plugin.py` (`max_retries=3`,
`throw_exception_if_retry_exceeded=True`, `TrackingScope.INVOCATION`,
`extract_error_from_result`, `on_tool_error_callback`), `workflow/_retry_config.py`;
`9cce97796` on main `0a39bd4e6` (the action-only callback measured on 2.16.1,
2.17.1 and main with a fake model). The snippets are this plugin's own, not
taken from any article; each was run on 2.16.1 and 2.17.1 with a fake model
(the third identical call refused and the count reset on the next turn, the cap
refusing per session, one retry of a failing read, the caller's `user_id`). Which control for which failure, limits in code rather
than the prompt, the loop breaker over `temp:` state with polling tools exempt,
the spend cap with its transaction guard, and no retry-reflection in front of
non-idempotent writes or rate limits: Aniket Agrawal, "Which ADK runtime control
to choose and when", Google Cloud Blog, 2026-12-17,
https://cloud.google.com/blog/topics/developers-practitioners/which-adk-runtime-control-to-choose-and-when/
(paraphrased, no phrase quoted, no code or figures reproduced; the eval cases are
this plugin's). Identity from `ToolContext`: Bobby Power, "From 24 hours to 6
seconds: Support agents with ADK and Cloud SQL", Google Cloud Blog, 2026-12-18,
https://cloud.google.com/blog/topics/developers-practitioners/from-24-hours-to-6-seconds-support-agents-with-adk-and-cloud-sql/
(paraphrased, no phrase quoted, no figures reproduced). Flat caps and heavy
legitimate work: Kevin Islas, "Catch token misuse with Agent Anomaly Detection",
Google Developers Blog, 2026-12-03,
https://developers.googleblog.com/catch-token-misuse-with-agent-anomaly-detection/
(paraphrased). `tool_context` left out of the declaration:
`tools/_automatic_function_calling_util.py`, `tools/function_tool.py`.
