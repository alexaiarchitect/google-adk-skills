# User simulation

## What it changes

A scripted case fixes the user's turns. A scenario case fixes the user's
**intent** and lets an LLM produce the turns:

```json
"conversation_scenario": {
  "starting_prompt": "I need to claim some expenses from last week's trip.",
  "conversation_plan": "Say you work in engineering. Ask about a 900 dollar flight, then a 40 dollar meal, without repeating the cost centre. Confirm both outcomes, then stop.",
  "user_persona": "NOVICE"
}
```

A case has either a `conversation` or a `conversation_scenario`, never both.

It buys phrasings and follow-ups nobody scripted, and users who say something
once and expect it remembered. It costs the reference.

There is no fixed expected invocation to compare against, so ADK returns
`NOT_EVALUATED` for reference-based metrics here, and raises for the ones that
require an expected invocation outright. Nothing in the schema forbids the
combination — **this plugin refuses it up front**, as its own rule, so you are
told when you write the config instead of after a paid run comes back blank.

## Writing the plan

The plan is the specification, so write behaviour rather than topic.

```
Bad:  Ask about expenses.
Good: Say you work in engineering. Ask about a 900 dollar flight, then a 40 dollar
      meal, without repeating the cost centre. If the agent asks for it again,
      say you already told it. Confirm both outcomes, then stop.
```

A good plan states **what the user reveals, and when** (a memory test without
scripted turns), **what they do not repeat** (where the interesting failures
live), and **when they stop** (or it runs until the cap).

**Let the user know more than they say.** Google's health-coach team (Jitprasert et al., below; not an ADK project) runs its production agent against simulated users for weeks and grades what it noticed. The useful part for a plan is the barrier between the two: the user has a state the agent never sees ("you slept badly all week; you answer briefly and skip what you promised; say why only if asked"), and the agent has to work it out from the turns and its tools. Put life events on a timeline in the plan ("by the third request the trip has moved to next month") instead of hoping an open-ended run produces one.

**Runs that span days.** Change only the clock and the storage, so the agent under test is the one you ship. ADK has no virtual clock for an eval: a simulated conversation happens in one sitting. Step the days yourself, one case per day, each seeded through `session_input.state` with what the previous day left behind (`/adk:eval-create` `case-taxonomy.md`, "Simulating time with state"), and have tools read today's date from state. `google.adk.platform.time.set_time_provider` changes only the times ADK itself records (on events, sessions, artifacts); a tool that calls `datetime.now()` still gets the real date.

## The simulator config

```json
"user_simulator_config": {
  "type": "llm_backed",
  "model": "gemini-flash-latest",
  "max_allowed_invocations": 8,
  "include_function_calls": false
}
```

| Field | Notes |
|---|---|
| `type` | `llm_backed`, or `llm_audio` for voice; a missing type is back-filled to `llm_backed` |
| `model` | set it: the default is a deprecated id. Prefer a model family other than the agent's (the id goes through ADK's model registry, so a `claude-...` id works once `anthropic` is installed): a simulator that shares the agent's habits tends to accept its phrasing and miss what a different speaker would trip on. With a `-latest` alias on a runner before 2.17.1, also set a `thinking_level` in `model_configuration` (`SIM035`, below) |
| `max_allowed_invocations` | the cap. `-1` removes it, which is rarely what you want |
| `include_function_calls` | whether the simulated user sees the agent's tool calls. Usually false: real users do not |
| `custom_instructions` | a Jinja template replacing the default simulator prompt |

A custom prompt **must** keep `{{ stop_signal }}`, `{{ conversation_plan }}` and
`{{ conversation_history }}`, with `{{ persona }}` optional. Without them the
simulator cannot see the plan or know when to stop.

## Which metrics work

| Works | Does not |
|---|---|
| the three `rubric_based_*` metrics | `tool_trajectory_avg_score` |
| `hallucinations_v1` | `response_match_score` |
| `safety_v1` | `final_response_match_v2` |
| `multi_turn_*` (Vertex) | `response_evaluation_score` |
| `per_turn_user_simulator_quality_v1` | |

The rule is simple: if a metric needs something the eval case declared in
advance — an expected trajectory or an expected answer — it cannot score a
conversation that was invented at runtime.

**Use two configs**, one for scripted and one for simulated cases. A shared one
applies half the metrics to half the cases and reads as a passing suite.

## Rubrics that suit simulated runs

Since there is no reference, the rubrics carry the assertion. The ones that earn
their place:

```
The agent uses a value the user gave earlier in the conversation instead of
asking for it again.

The agent does NOT call `submit_claim` when the cost centre is frozen.

When the agent declines, its response names the specific constraint that blocked
the request.
```

Each is true-or-false about a transcript, whatever the simulated user said. The
first needs the whole conversation, so score it with
`rubric_based_multi_turn_trajectory_quality_v1`; the final-response judge is shown
one invocation at a time.

## Generating scenarios

```bash
adk eval_set generate_eval_cases <agent-dir> <eval_set_id> \
    --user_simulation_config_file generation_config.json
```

The generation config takes a `count`, a `generation_instruction`, an
`environment_context` and a `model_name`. It calls the Vertex AI evaluation SDK,
so it needs a project and location.

Treat the output as a draft: generated scenarios drift toward the obvious and
sometimes ask for what the agent cannot do. Read them before committing.

## Cost

Every turn costs two model calls — one for the simulated user, one for the agent
— plus the judge calls for each metric on each invocation. With
`max_allowed_invocations: 8` and two judge metrics at three samples, a single case
can be over sixty calls. Cap the conversations, and keep simulated suites in the
nightly tier.

## Live and voice

A voice agent runs on a Live API model and hears audio, so its suite has to speak. `type: llm_audio` keeps the LLM simulator for deciding *what* the user says and adds a text-to-speech step for *how* it sounds; `live_model_config` sends the run down ADK's live inference path. Both shapes are identical on 2.12.0 and 2.13.0; through 2.13.0 the audio simulator class is marked experimental (2.14.0 graduates it, `1112606c2`).

The same two case kinds apply:

- **Scenario** — `conversation_scenario` with a plan and a persona; the simulated
  user improvises and hangs up when the plan is done. Use these for coverage.
- **Fixed** — a scripted `conversation`, each user turn spoken verbatim. Use these
  for regressions, where the same words must produce the same behaviour.

```json
{
  "criteria": {"rubric_based_multi_turn_trajectory_quality_v1": {
    "threshold": 0.7,
    "judge_model_options": {"judge_model": "gemini-flash-latest", "num_samples": 3}}},
  "live_model_config": {"timeout_seconds": 300},
  "user_simulator_config": {
    "type": "llm_audio",
    "model": "gemini-flash-latest",
    "max_allowed_invocations": 10,
    "audio_model": "cloud_tts",
    "audio_model_configuration": {"speech_config": {
      "voice_config": {"prebuilt_voice_config": {"voice_name": "en-US-Studio-O"}},
      "language_code": "en-US"}},
    "include_text_with_audio": true
  }
}
```

| Field | Default | Notes |
|---|---|---|
| `audio_model` | `cloud_tts` | Cloud Text-to-Speech; or a Gemini TTS model id, in which case also set `"response_modalities": ["AUDIO"]` in `audio_model_configuration` |
| `...speech_config.voice_config.prebuilt_voice_config.voice_name` | `en-US-Studio-O` | a Cloud TTS voice matching the language, or a Gemini TTS voice name |
| `...speech_config.language_code` | `en-US` | BCP-47 |
| `max_allowed_invocations` | 20 | the opening prompt counts as one |
| `model` | `gemini-2.5-flash` | the text model behind the simulated user; name it |
| `include_text_with_audio` | true | sends the text alongside the audio part |
| `live_model_config.timeout_seconds` | 300 | the only key; ADK enforces no bound |

**Nothing in the audio block is required, and typos are accepted silently** (`extra="allow"`): `{"type": "llm_audio"}` alone validates, and a misspelled top-level key such as `max_allowed_invocation` is kept and ignored, so the cap silently falls back to 20. `validate_sim_config.py` catches what ADK lets through: `SIM034` an unknown key in `user_simulator_config`, `SIM032` a `timeout_seconds` ≤ 0, `SIM033` a `live_model_config` while the agent's model is not a Live model. Generate the block rather than typing it: `gen_sim_config.py --kind user --audio [--audio-model M] [--voice V] [--language L] [--live-timeout S]` (the last adds `live_model_config`).

**Omit `live_model_config` and the same cases run in text**, through the
ordinary path, which is a cheap way to debug a plan before paying for audio.

**Which architecture the run exercises.** With `live_model_config` the eval drives the agent's `run_live`, so it tests whatever the agent's `model` is: a native-audio Live model (`gemini-3.8-live`, GA on AI Studio and Agent Platform; `gemini-3.8-live-extended-thinking`, AI Studio, 2.10+, every tool non-blocking; `gemini-3.1-flash-live-preview`; `gemini-live-2.5-flash-native-audio`) or a cascade, `CascadeLive(model=<text model>, stt=GeminiSTT(), tts=GeminiTTS())` (2.13.0+, experimental), where speech-to-text and text-to-speech wrap a text model. Without it the run takes `run_async`: a cascade then runs text-only through its inner model, a native-audio model is not usable, and streaming tools do not stream (`AGT081`; `/adk:agent-create` `live-agents.md`).

**Streaming tools change what to grade.** A voice agent with a streaming tool acknowledges the request and narrates progress before the result lands, and a barge-in does not cancel the tool. Grade that order ("acknowledges the request before giving figures"; "the figures match the final tool update"), not the number of updates; leave headroom in `max_allowed_invocations` and `timeout_seconds` for narrated turns; and give an interrupting persona a case that still expects the result.

**Metrics.** Judge the whole conversation with a rubric on intent rather than wording — `rubric_based_multi_turn_trajectory_quality_v1` at around 0.7 is the example in Google's live-evaluation post — and add per-turn metrics where a turn has a checkable outcome. Speech recognition varies, so exact text matching on a spoken turn measures the transcriber as much as the agent.

**Vary the voice and the user.** Several voices and accents (one config or run per voice) and personas, `NOVICE` among them; a voice agent that only understands one studio voice is untested. Keep the cap and timeout tight: a looping live conversation pays TTS, Live API and judge calls on every turn.

**Credentials.** The run needs the Live API for the agent's model and TTS for the simulator: `cloud_tts` calls Cloud Text-to-Speech in `GOOGLE_CLOUD_PROJECT` (ADC, the API enabled); a Gemini TTS id goes through the same Gemini or Vertex credentials as any model. `check_env.py` reports what it can see.

**In `adk web`**, the eval dialog's **Standard | Live** toggle sets modality, voice and language; results show a transcript rebuilt from the audio with a clip per turn. Listen to a few before trusting a score.

**Deterministic checks on what was said.** The `adk-recipes` voice agent
(`core/python/adk-voice-agent`) is the fullest worked example. Its voice suite
(`system1.json`, 29 cases, agents-cli format) runs `agents-cli eval generate
--mode adk_live` against a per-case server whose computer and apps are scripted,
so every run meets the same world. Most of its metrics are deterministic graders
over the trace: the tool trajectory (required and forbidden tools, order,
arguments), contract invariants (two-turn spoken consent before an irreversible
action, requests passed on verbatim, real thread ids, no polling), hand-off
alignment, spoken compliance (no ids, file paths, markdown, URLs, diffs or stack
traces read aloud) and delivery (length, a spoken answer); only case rubrics,
spoken delivery and conversation quality go to a judge. `make test` runs offline
and keeps, per case, a good and a known-bad trace, asserting that each grader
passes the first and fails the second with the expected explanation, so a grader
that can no longer fail is caught. Take the pattern, not the code: in ADK a spoken
check is a custom metric (`custom_metrics` with a `code_config`) over the
invocation text, and the can-fail test is a plain pytest over saved traces.
**From 2.14.0 (`8cd3b12c8`)** live evals keep Gemini Live's standalone usage
reports, so `token_usage_v1` under `live_model_config` stops reading zero or low;
through 2.13.0 do not budget live runs on it.

**Where it runs.** Google's post recommends live evals in CI before release; in this plugin's tiers, nightly or release (every turn spends on TTS, the Live API and the judge). A few fixed conversations can gate a PR when budget allows.

## When a simulated suite goes red

Check the harness before the agent. `per_turn_user_simulator_quality_v1` scores whether the simulated user behaved as instructed; if it did not, the agent's failure may be a reasonable response to an unreasonable user. The health-coach team runs the same check as a pass of its own, apart from the one that grades the agent, so the simulator's slips are not booked against it.

When a long run breaks late, test the fix from just before the break rather than replaying everything; that team reloads a saved snapshot of the whole simulation. ADK saves none, but in a session you drive yourself `await runner.rewind_async(user_id=..., session_id=..., rewind_before_invocation_id=...)` takes session state and artifacts back to before that turn (not `app:` or `user:` state, and not your external systems), and for an eval case the state at that point goes into `session_input.state`.

**Versions.** The user-simulation and evaluation classes are stable from 2.14.0 (`1112606c2`; 2.13.0 prints `[EXPERIMENTAL]`). Through 2.14.1 `per_turn_user_simulator_quality_v1` makes one judge call at a time whatever `parallelism_limit` says, and reads an agent's thought parts as part of its reply (`AGT087`); 2.15.0 honours the limit (`656696c4d`, default 1 stays serial) and skips thoughts (`dd7161f7a`). For case-level concurrency use the top-level `parallelism` (2.14.0+). From 2.15.0 a Gemini 4 user-simulator model (`llm_backed` and the audio simulator) left on its default thinking config is sent `thinking_level=MEDIUM` instead of the 10240-token budget (`36ac021eb`); a config you set is untouched, other models keep the budget, and the judge metrics send no thinking config at all (default judge `gemini-2.5-flash`). From 2.17.1 the unnumbered `-latest` aliases count as Gemini 4 or newer here too (`8921b94f3`); through 2.17.0 a simulator on `gemini-flash-latest`, this plugin's own template default, gets the 10240-token budget, which upstream says Gemini 4 on Vertex AI rejects (not measured here). `validate_sim_config.py` notes that on a probed runner before 2.17.1 (`SIM035`, info).

---

Sources: `adk-python: evaluation/conversation_scenarios.py`,
`evaluation/simulation/llm_backed_user_simulator.py`,
`evaluation/simulation/_llm_audio_user_simulator.py`
(`LlmAudioUserSimulatorConfig`, defaults and `extra="allow"` measured on 2.12.0
and 2.13.0), `evaluation/simulation/_cloud_tts_llm.py` (Cloud TTS voices,
`GOOGLE_CLOUD_PROJECT`), `LiveModelConfig` in `evaluation/eval_config.py`,
`evaluation/simulation/user_simulator_provider.py`, `evaluation/eval_config.py`,
`cli/cli_tools_click.py`; `adk-docs: docs/evaluate/user-sim.md`,
`docs/evaluate/criteria.md`. The two case kinds in live mode, the
conversation-level rubric, the text fallback, voices and personas, the `adk web`
Live toggle and the CI recommendation are paraphrased from Stephen Allen, "How to
Evaluate Live & Voice Agents in ADK", Google Developers Blog, 2026-08-24,
https://developers.googleblog.com/how-to-evaluate-live-voice-agents-in-adk/ (its
example uses a Gemini TTS model, the "Kore" voice and a cap of 10; those are
choices, not ADK defaults). Architectures and model ids: `adk-docs:
docs/live/models.md`, `docs/live/architectures/{index,cascade}.md` (`49c928f1e`);
`evaluation/evaluation_generator.py` (`run_live` under `live_model_config`, read
on 2.13.0). Streaming tools and barge-in: Allen and Sato, "Step by Step guide:
Build a Voice Agent That Never Goes Silent using ADK", Google Developers Blog,
2026-10-19,
https://developers.googleblog.com/step-by-step-guide-build-a-voice-agent-that-never-goes-silent-using-adk/.
Deterministic spoken checks: `adk-recipes: core/python/adk-voice-agent/{docs/evals.md,AGENTS.md,tests/eval/,tests/unit/}`
at `584a7e634` (Apache-2.0; layout described, graders not copied); live usage:
`evaluation/evaluation_generator.py` (`8cd3b12c8`, in 2.14.0); `656696c4d`, `dd7161f7a`
read on main `efc7717bf` (both in 2.15.0); `36ac021eb` (`utils/model_name_utils.py`,
`llm_backed_user_simulator.py`) and `JudgeModelOptions` read at `802db43ab`; `LLMRegistry.resolve` in `llm_backed_user_simulator.py` at tag `v2.17.1`; the `-latest` aliases (`utils/_model_name_utils.py`, `8921b94f3`, tag `v2.17.1`), the simulator's thinking config measured on 2.16.1, 2.17.0 and 2.17.1. Simulator from another family: Anant Nawalgaria, Sri Gourisetti, Douglas Gebert, Ashish Chauhan, George Rooney, David Stone, Juan Bustos and Ivan Nardini, "Self evolving AI in practice: Six emerging enterprise patterns", Google Developers Blog, 2026-12-18, https://developers.googleblog.com/self-evolving-ai-in-practice-six-emerging-enterprise-patterns/ (paraphrased, no figures reproduced). Hidden user state, scheduled events, production agent with only clock and storage swapped, the separate simulator check and retrying from a snapshot: Akekawit Jitprasert et al., "Longitudinal simulations for evaluating AI health agents", Google Developers Blog, 2026-12-07, https://developers.googleblog.com/evaluating-personal-ai-agents-with-longitudinal-simulation/ (no ADK content; paraphrased, no phrase quoted, no figures reproduced; the ADK mapping is this plugin's). `platform/time.py` measured on 2.16.0 (present on 2.9.2); `runners.py` (`rewind_async`) and `adk-docs: docs/sessions/session/rewind.md` (limits).
