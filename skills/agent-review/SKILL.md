---
name: agent-review
description: >-
  Report-only review of an existing Google ADK Python agent, read statically so
  it works on a project that does not yet run. Checks loader and naming rules,
  model policy (deprecated, preview and hardcoded ids), the constructor kwargs
  that raise, tool contracts (docstrings, type hints, return shapes, raising
  versus returning errors), state writes that never persist, App wiring, ADK 2.x
  drift such as the deprecated workflow shells and global_instruction, backend
  configuration, and whether the instruction has branches an eval case could
  cover. Optionally imports the agent the way ADK does, to prove it loads. Use
  when asked to "review / lint / check my ADK agent", "is this ADK 2
  compatible", "why won't adk find my agent", "why does my agent fail at
  startup", or before trusting an agent you did not write. Don't use for evalset
  quality (use `/adk:eval-review`), runtime misbehaviour (use
  `/adk:agent-debug`), or building a new agent (use `/adk:agent-create`).
argument-hint: "[agent-dir]"
allowed-tools: Read, Grep, Glob, AskUserQuestion, Skill, Bash(python3 *), Bash(uv run *)
---

# Review an ADK agent

Static first, because a review that needs the project to run is useless exactly
when you need it most. Nothing here imports the agent unless you ask for the load
check.

**This skill reports. It does not edit.** Fixes happen after the user has seen
the findings and chosen.

`${CLAUDE_SKILL_DIR}` is set by the skill runtime to this skill's own
directory. Use it verbatim in every command below; a sibling skill's scripts
are at `${CLAUDE_SKILL_DIR}/../<skill>/scripts/`.

## Flow

1. **Review.**

   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/lint_agent.py <agent-dir>
   ```

   Optionally prove it loads, which needs an interpreter with ADK:

   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/load_agent.py <agent-dir>
   ```

2. **Report** in severity order, leading with the count: "2 errors, 5 warnings".
   An error means ADK will reject it or the behaviour cannot work; a warning
   means it runs, but not as intended.

3. **Options.** Typically: fix the errors, address the model policy, add an App
   export, migrate the deprecated workflow shells, or move on to eval coverage.

4. **Confirm before editing anything.** If the user wants fixes applied, make the
   smallest change that addresses each finding, and re-run the review.

## The fourteen dimensions

| # | Dimension | What goes wrong |
|---|---|---|
| 1 | loader and naming | nothing loadable exported; a name that is not an identifier, or is `user`; two agents in the tree with one name (`AGT015`); an app directory `adk` cannot load (`ENV015`) |
| 2 | model policy | retiring `gemini-2.0-flash` / `gemini-2.5-flash` (a plugin policy, so a warning), preview ids, hardcoded dated ids; a `max_output_tokens` below 1024 on a thinking model (`AGT084`); thoughts graded by a judge metric (`AGT087`); sampling settings on a Claude model (`AGT090`); a search tool beside transfer targets on a model ADK treats as pre-Gemini-3 (`AGT099`) |
| 3 | agent configuration | sampling kwargs passed directly; `generate_content_config` carrying tools, system_instruction, response_schema or `http_options.base_url` (`AGT003`); `max_parallel_workers=` on an `LlmAgent` (`AGT085`); an agent callback whose `escalate` is dropped (`AGT100`); `RetryConfig(exceptions=)` not a list (`AGT101`) |
| 4 | tool contracts | no docstring, no `Args:`, untyped parameters, raising instead of returning, no `status`; an `Enum` parameter used as a string (`AGT086`); the caller's identity as a model-filled parameter (`AGT102`) |
| 5 | state | `session.state[...] = ...` on a service-fetched session; an instruction `{key}` nothing writes or seeds (`AGT080`) |
| 6 | App wiring | no `App`, so plugins, caching and resumability cannot reach a run; a plugin order that skips later callbacks (`AGT092`) |
| 7 | 2.x drift | `SequentialAgent` / `ParallelAgent` / `LoopAgent`, `global_instruction`, YAML config agents |
| 8 | environment | no backend configured; missing project or location |
| 9 | eval readiness | an instruction with no branch, so there is nothing to test |
| 10 | blocking calls | `time.sleep`, `requests`, `subprocess` in a synchronous tool |
| 11 | context caching | a cached prefix that changes per request, a long instruction nothing caches, an out-of-range `ContextCacheConfig`, caching no eval case can exercise (`AGT060`–`AGT063`), and plugin imports that need 2.11 or a public path (`AGT065`, `AGT066`), and a prefix too small for the cache floor (`AGT067`) |
| 12 | skills | a `SKILL.md` ADK will reject, instructions too long to disclose progressively, an agent instruction that repeats a skill's body, a description too vague to trigger it, lifecycle settings out of range (`AGT070`–`AGT075`), two sibling skills described in mostly the same words (`AGT083`) |
| 13 | context engineering | an `EventsCompactionConfig` ADK rejects, long conversations with no compaction, a sub-agent scoped wider than its job, a tool returning a large inline blob instead of an artifact (`AGT076`–`AGT079`), memory tools inside an `AgentTool` (`AGT082`), stale task markers in instruction or skill text (`AGT088`) |
| 14 | streaming tools | an async-generator tool on a text model, or on a live model whose evals lack `live_model_config` (`AGT081`) |

## Decision rules

- **Errors are things ADK rejects or behaviour that cannot work.** A reserved
  name, a forbidden `generate_content_config` field, a state write that never
  persists. Fix these first: some stop the agent loading at all.
- **Warnings run but mislead.** A deprecated workflow shell still works today,
  and so does a retiring model id. Say when the clock is ticking rather than
  implying it is broken — and where the clock is this plugin's policy rather
  than ADK's, say whose policy it is.
- **A hardcoded model id is a warning, not a style note.** Dated ids get retired,
  and the agent stops working on a date nobody wrote down.
- **A raising tool is worth explaining, not just flagging.** An exception ends the
  invocation; a returned error is an observation the model can act on. That is
  the difference between an agent that self-corrects and one that gives up.
- **A streaming tool belongs to a live agent.** `AGT081` as a warning means a
  text agent has an async-generator tool: on 2.12+ its second `yield` aborts a
  `run_async` run, on 2.9 its body never runs. As an info it means the agent is
  live but no eval config sets `live_model_config`, so evals never exercise the
  streaming. Point at `../agent-create/references/live-agents.md`.
- **Released behaviour decides the severity; the target is 2.17.** `AGT082`
  (memory tools inside an `AgentTool`) warns only for `--adk-version` ≤ 2.13.0,
  where they search a fresh, empty store; 2.14.0 shares the parent's memory.
  `ENV015` is an error when the loader refuses the app directory name (a hyphen,
  dot, space or non-ASCII letter) and an info for a keyword or leading digit.
  `AGT085` (`max_parallel_workers=` on an `LlmAgent`) is an error on every
  release through 2.14.1; 2.15.0 (or unprobed) narrows it to a value below 1 or
  no `parallel_worker=True`. Never flag `@node` / `Node`.
- **Three 2.14.0 checks, one each for 2.15.0, 2.15.1 and 2.16.0.** `AGT086` (error): an `Enum`-typed tool parameter
  compared or used as a string, which 2.14.0 breaks by passing members; fix with
  the member, `.value` or `enum.StrEnum`. `AGT087` (warn): thoughts
  (`include_thoughts=True`, a planner, a remote A2A agent) in a project graded by
  a judge metric, which reads them as the answer through 2.14.1; fix with
  `include_thoughts=False` for evals (`model-policy.md`). `AGT088` (info): a
  task marker with a ticket reference in an instruction or skill text, which
  can send the agent on a detour; resolve or delete it. `AGT089` (info): an
  `McpInstructionProvider` without `arguments=`, which from 2.15.0 sends the
  prompt no arguments (none filled from state); pass them if the prompt declares any.
  `AGT090`: `temperature` / `top_p` / `top_k` on a Claude model, an error on
  2.15.0 or older (every call raises `TypeError` with anthropic 1.0+), a warning
  from 2.15.1 (dropped on anthropic 2.x), info with thinking or effort on;
  remove them and steer with the instruction (`model-policy.md`). `AGT091`:
  `retry_config` assigned to a built `Workflow` (or in its `model_post_init`),
  an error from 2.16.0 (frozen field, pydantic `ValidationError`), info on
  2.15.1 or older; pass it to the constructor, `node(wf, retry_config=)` or `model_copy(update=)`.
- **Four bugs live through 2.16.1, fixed in 2.17.0.** They warn only on a runner
  at 2.16.1 or older. `AGT092`: a bundled plugin listed before others ends the
  plugin chain, so list it last. `AGT093`: `Workflow(graph=...)` nested in
  another workflow hands on `None`; use `edges=`. `AGT094` (error): a custom
  `EvalSetResultsManager` without `multi_run_case_summaries` fails a multi-run
  eval after the last run. `AGT095` (warn): `auth_config` given to `node()` /
  `build_node()` around something already a node is dropped, so the node runs
  without credentials; put it on the function's own `@node` or `FunctionNode`
  (2.17.0 raises for the shapes it cannot keep, so an error there).
- **One check for 2.17.1, two for main, one heuristic.** `AGT099` (error): `google_search`,
  `VertexAiSearchTool` without `bypass_multi_tools_limit=True` or
  `EnterpriseWebSearchTool` on an agent with sub-agents it can transfer to raises
  on the first turn for Gemini 1.x/2.x ids, and for the `-latest` aliases through
  2.17.0; info for a search sub-agent that cannot transfer back.
  `AGT100` (warn through 2.17.1): an agent callback that only sets
  `actions.escalate`, `transfer_to_agent` or `skip_summarization` loses it, so a
  `LoopAgent` runs to `max_iterations`; write a state key in the same callback.
  `AGT101`: `RetryConfig(exceptions=)` as a string (never retries through 2.17.1),
  a bare class (raises everywhere) or a dict; pass a list. `AGT102` (info,
  heuristic): a tool parameter `user_id`, `account_id`, `tenant_id` or
  `customer_id` the model fills; read identity from `tool_context`, or authorise
  inside the tool. A git-main build reports 2.17.1: pass `--adk-version main`.
- **Classifiers (labs).** `AGT096` (error): `OpenAIDecisionsClassifier` or
  `TypesafeClassifier` imported from `google.adk.labs.classifiers`, which never
  exports them; import from `google.adk.integrations.*`. `AGT097`: `questions=`,
  `route_fn=`, `routes=` on `ClassifierNode` or Vertex arguments on
  `GeminiDecisionsClassifier`, new in 2.17.0 and ignored by 2.16.1 (warn), or an
  error when `questions=` replaces `question=`; from 2.17.0, an error for
  `route_fn=` or `routes=` beside `question=`, which raises there. `AGT098` (info): a confirmation
  predicate or blocking `before_tool_callback` whose `except` handler lets the
  call run; a failed check should ask or block.
- **Two infos that read like style notes and are not.** `AGT083`: the model
  picks a skill from its name and description alone, so two descriptions in the
  same words let the broader skill take the other's requests; suggest rewording
  and a negative sibling activation case (`/adk:eval-create`). `AGT084`: an
  output cap under 1024 on a thinking model is a ceiling, not a thinking budget,
  so hard turns come back truncated; suggest `thinking_config` or the
  instruction instead. Both are static and version-independent.
- **The load check is optional and it costs an import.** Offer it when the static
  review is clean but the agent is reported not to work, or when the user is
  mid-migration.
- **Report only.** Do not edit as part of reviewing, even for something obvious.

## References

| Question | File |
|---|---|
| Every finding id, what triggers it, and its ADK source | [review-checklist.md](references/review-checklist.md) |
| The model policy and why it exists | [model-policy.md](references/model-policy.md) |
| Decoding a failed load | [load-check.md](references/load-check.md) |
| Context caching: the decision, the prefix rules, measuring it | [`../agent-create/references/context-caching.md`](../agent-create/references/context-caching.md) |
| Skills: frontmatter limits, progressive disclosure, lifecycles | [`../agent-create/references/skills-and-progressive-disclosure.md`](../agent-create/references/skills-and-progressive-disclosure.md) |
| Context engineering: compaction, `include_contents`, artifacts | [`../agent-create/references/context-engineering.md`](../agent-create/references/context-engineering.md) |
| Live agents: streaming tools, `stop_streaming`, `run_live` vs `run_async` | [`../agent-create/references/live-agents.md`](../agent-create/references/live-agents.md) |

The 1.x-to-2.x drift table lives in the router skill:
`../adk/references/adk-1x-to-2x-migration.md`.

## Scripts

| Command | Does | Exit codes |
|---|---|---|
| `scripts/lint_agent.py <agent-dir> [--strict] [--no-backend] [--adk-version V] [--json]` | the static review, fourteen dimensions (streaming tools: `AGT081`, warn on a text model, info on a live one whose evals lack `live_model_config`); `--adk-version` stands in for the resolved runner in version-gated checks (`AGT066`, `AGT074`, `AGT082`, `AGT085`, `AGT086`, `AGT087`, `AGT089`, `AGT090`, `AGT091`, `AGT092`, `AGT093`, `AGT094`, `AGT095`, `AGT097`, `AGT099`, `AGT100`, `AGT101`; without it the review is written for the 2.17 target, and `main` stands for a git-main build) | 0 clean, 1 findings, 2 no agent |
| `scripts/load_agent.py <agent-dir> [--json]` | imports it the way ADK does | 0 loaded, 1 did not load, 2 no runner |

## Completion checklist

- [ ] The review ran and its counts were reported.
- [ ] Every error was explained with its consequence, not just its rule.
- [ ] Model policy findings name the replacement.
- [ ] Deprecated APIs were linked to their 2.x replacement.
- [ ] Nothing was edited without the user asking.
- [ ] If the agent has no evalset, the user was pointed at `/adk:eval-create`.
