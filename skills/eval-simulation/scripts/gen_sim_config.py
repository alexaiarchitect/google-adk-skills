#!/usr/bin/env python3
"""Generate a user-simulation or environment-simulation configuration.

**User simulation** replaces fixed turns with an LLM playing the user against a
plan. It goes in the eval config as `user_simulator_config`, and it constrains
which metrics can run: a simulated conversation has no fixed reference, so
reference-based metrics are out.

**Environment simulation** fakes the *tools* instead of the user: mocked
responses, injected errors, injected latency. It is how you test failure paths
without breaking anything real, and it is configured on the agent side rather
than in the eval config. The generated document validates as
`EnvironmentSimulationConfig`. Both features print `[EXPERIMENTAL]` warnings through 2.13.0; 2.14.0 graduated user
simulation and environment simulation; `ADK_SUPPRESS_EXPERIMENTAL_FEATURE_WARNINGS=1`
silences them.

    gen_sim_config.py --kind user [--model M] [--max-invocations N] [--out F]
    gen_sim_config.py --kind user --audio [--audio-model cloud_tts] [--voice NAME]
                      [--language CODE] [--live-timeout SECONDS] [--out F]
    gen_sim_config.py --kind env --tools lookup_policy,submit_claim [--out F]
    gen_sim_config.py --kind generate --count 10 [--out F]

**Voice.** `--audio` writes an `llm_audio` simulator: it speaks its turns, by
default through Cloud Text-to-Speech (`audio_model` "cloud_tts"; a Gemini TTS
model name also works) in the voice `--voice` names (ADK's default
en-US-Studio-O) and the language `--language` names (en-US). The nesting is
`audio_model_configuration.speech_config.voice_config.prebuilt_voice_config.
voice_name` and `audio_model_configuration.speech_config.language_code`.
`--live-timeout S` adds a top-level `live_model_config` with `timeout_seconds`,
which makes `adk eval` run inference over the Live API (ADK's default is 300
seconds); omit it to run the same cases in text. ADK requires none of these
fields (all have defaults) and keeps unknown keys silently, which is why they
are written out in full here.

Exit codes: 0 written, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from adk_skills.env import default_judge_model, detect_backend
from adk_skills.report import EXIT_OK, EXIT_USAGE
from adk_skills.templating import WritePlan, dumps_json

#: `LlmAudioUserSimulatorConfig` defaults (2.12.0 = 2.13.0).
DEFAULT_AUDIO_MODEL = "cloud_tts"
DEFAULT_VOICE = "en-US-Studio-O"
DEFAULT_LANGUAGE = "en-US"


def user_config(
    model: str,
    max_invocations: int,
    audio: bool,
    *,
    audio_model: str | None = None,
    voice: str | None = None,
    language: str | None = None,
    live_timeout: int | None = None,
) -> dict:
    simulator: dict = {
        "type": "llm_audio" if audio else "llm_backed",
        "model": model,
        # A simulated conversation has no natural end, so cap it: every turn
        # costs a model call for the simulator and one for the agent.
        "max_allowed_invocations": max_invocations,
        "include_function_calls": False,
    }
    if audio:
        simulator["audio_model"] = audio_model or DEFAULT_AUDIO_MODEL
        simulator["audio_model_configuration"] = {
            "speech_config": {
                "voice_config": {"prebuilt_voice_config": {"voice_name": voice or DEFAULT_VOICE}},
                "language_code": language or DEFAULT_LANGUAGE,
            }
        }
    document: dict = {"user_simulator_config": simulator}
    if live_timeout is not None:
        # `LiveModelConfig.timeout_seconds` is an int.
        document["live_model_config"] = {"timeout_seconds": int(live_timeout)}
    return document


def env_config(tools: list[str], model: str) -> dict:
    """An EnvironmentSimulationConfig with every injection switched off.

    `injection_probability` defaults to **1.0**, so an injection nobody disabled
    fires on every call. This writes 0.0 explicitly; a case that is about a
    failure path raises one of them to 1.0.

    `mock_strategy_type` is an enum serialized by *value*: 0
    MOCK_STRATEGY_UNSPECIFIED, 1 MOCK_STRATEGY_TOOL_SPEC, 2
    MOCK_STRATEGY_TRACING (deprecated in ADK; use TOOL_SPEC with tracing input).
    The member *names* are rejected by the real model, so this must stay an int.

    0 is legal here only because `injection_configs` is non-empty. With no
    injection hit ADK logs a warning and returns None, so the real tool runs.
    """
    return {
        "simulation_model": model,
        "tool_simulation_configs": [
            {
                "tool_name": tool,
                "mock_strategy_type": 0,
                "injection_configs": [
                    # Exactly one of injected_error / injected_response per entry.
                    {
                        "injection_probability": 0.0,
                        "injected_error": {
                            "injected_http_error_code": 503,
                            "error_message": (
                                f"TODO: the error {tool} should return when the "
                                "backend is unavailable."
                            ),
                        },
                    },
                    # Latency attaches to an error or response entry; a
                    # latency-only entry is rejected. Capped at 120 seconds.
                    {
                        "injection_probability": 0.0,
                        "injected_latency_seconds": 5.0,
                        "injected_response": {"TODO": f"the slow but successful result of {tool}"},
                    },
                ],
            }
            for tool in tools
        ],
    }


def generation_config(count: int, model: str) -> dict:
    return {
        "count": count,
        "model_name": model,
        "generation_instruction": (
            "TODO: what kinds of conversation to generate. Name the behaviours worth "
            "covering, not just the topic: a user who omits a required value, one who "
            "changes their mind, one who asks for something the policy forbids."
        ),
        "environment_context": (
            "TODO: what the simulated user knows about the domain, in a sentence or two."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--kind", choices=("user", "env", "generate"), required=True)
    parser.add_argument("--model", help="defaults to MODEL_NAME from the agent's .env")
    parser.add_argument("--agent-dir")
    parser.add_argument("--max-invocations", type=int, default=8)
    parser.add_argument("--audio", action="store_true", help="llm_audio simulator")
    parser.add_argument(
        "--audio-model",
        help=(f"with --audio: cloud_tts or a Gemini TTS model (default {DEFAULT_AUDIO_MODEL})"),
    )
    parser.add_argument(
        "--voice",
        metavar="NAME",
        help=f"with --audio: prebuilt voice name (default {DEFAULT_VOICE})",
    )
    parser.add_argument(
        "--language",
        metavar="CODE",
        help=f"with --audio: speech language code (default {DEFAULT_LANGUAGE})",
    )
    parser.add_argument(
        "--live-timeout",
        type=int,
        metavar="SECONDS",
        help=(
            "add live_model_config.timeout_seconds: run inference over the "
            "Live API (ADK default 300)"
        ),
    )
    parser.add_argument("--tools", default="", help="comma-separated, for --kind env")
    parser.add_argument("--count", type=int, default=10, help="scenarios to generate")
    parser.add_argument("--out")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    backend = detect_backend(args.agent_dir) if args.agent_dir else None
    model = args.model or default_judge_model(backend)

    voice_flags = [
        flag
        for flag, value in (
            ("--audio-model", args.audio_model),
            ("--voice", args.voice),
            ("--language", args.language),
        )
        if value
    ]
    if voice_flags and not (args.kind == "user" and args.audio):
        print(f"error: {', '.join(voice_flags)} need --kind user --audio", file=sys.stderr)
        return EXIT_USAGE
    if args.live_timeout is not None and args.kind != "user":
        print("error: --live-timeout needs --kind user", file=sys.stderr)
        return EXIT_USAGE
    if args.live_timeout is not None and args.live_timeout <= 0:
        print("error: --live-timeout must be a positive number of seconds", file=sys.stderr)
        return EXIT_USAGE

    if args.kind == "user":
        document = user_config(
            model,
            args.max_invocations,
            args.audio,
            audio_model=args.audio_model,
            voice=args.voice,
            language=args.language,
            live_timeout=args.live_timeout,
        )
        note = (
            "Merge this into your eval config. Reference-based metrics cannot score "
            "simulated conversations; use rubric-based, hallucinations_v1, safety_v1 "
            "or multi_turn_* instead."
        )
    elif args.kind == "env":
        tools = [t.strip() for t in args.tools.split(",") if t.strip()]
        if not tools:
            print("error: --kind env needs --tools", file=sys.stderr)
            return EXIT_USAGE
        document = env_config(tools, model)
        note = (
            "This configures the tool side, not the eval config. Attach it with "
            "EnvironmentSimulationFactory.create_plugin(config) in App(plugins=[...]), or "
            "EnvironmentSimulationFactory.create_callback(config) as an agent's "
            "before_tool_callback; the config classes import from "
            "google.adk.tools.environment_simulation.environment_simulation_config. "
            "injection_probability defaults to 1.0, so every entry here sets 0.0 "
            "explicitly - raise one to 1.0 in the case that is about that failure. "
            "mock_strategy_type is an integer (0 unspecified, 1 tool spec, 2 tracing - "
            "deprecated); the member names do not validate. It prints [EXPERIMENTAL] "
            "warnings through 2.13.0; 2.14.0 graduated user simulation and "
            "environment simulation; ADK_SUPPRESS_EXPERIMENTAL_FEATURE_WARNINGS=1 silences "
            "them."
        )
    else:
        document = generation_config(args.count, model)
        note = (
            "Use with `adk eval_set generate_eval_cases <agent-dir> <eval_set_id> "
            "--user_simulation_config_file <this file>`. It calls the Vertex AI "
            "evaluation SDK, so it needs a project and location."
        )

    rendered = dumps_json(document)
    plan = WritePlan()
    if args.out:
        plan.add(args.out, rendered, force=args.force)
    written = plan.apply() if args.out else []

    if args.json:
        print(
            json.dumps(
                {
                    "kind": args.kind,
                    "config": document,
                    "model": model,
                    "written": written,
                    "note": note,
                },
                indent=2,
            )
        )
    else:
        print(rendered)
        print(note)
        for path in written:
            print(f"wrote {path}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
