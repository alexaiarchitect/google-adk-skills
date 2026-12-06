"""Stdlib-only helpers shared by the `adk` plugin's skill scripts.

Nothing in this package imports `google.adk`. Agent code is read with `ast`,
never executed, so every validator runs in any Python 3.10+ interpreter even
when the target project's virtualenv is missing or broken. Scripts that truly
need ADK shell out through :mod:`adk_skills.adk_subprocess`.
"""

__version__ = "0.1.0"

# The ADK release this plugin's rules were checked against.
ADK_TARGET = "2.16"

# The oldest release still expected to work. Everything the plugin does runs on
# 2.9 as well; where behaviour differs (the efficiency metrics, the
# `AgentEvaluator` zero-case error, skill lifecycles from 2.10, an optional
# rubric `text_property` and `adk run --state_file` from 2.12, the `adk eval` exit
# code and drive-qualified ids from 2.13, Enum members as tool arguments,
# `multi_run_config` and `adk eval --num_runs` / `--parallelism` from 2.14,
# pass@k / pass^k criteria, `tool_parameter_match`, `LlmAgent.max_parallel_workers`,
# the trajectory and judge fixes and `McpInstructionProvider(arguments=)` from
# 2.15, Claude sampling settings on anthropic 1.x / 2.x from 2.15.1, a frozen
# `Workflow.retry_config` (`f04b5fe42`, AGT091), judge labels that
# `final_response_match_v2` reads in any case or as several words (`f9c5331fb`,
# CFG080) and the `AgentEvaluator` detail table without the tabulate crash
# (`0cbbe7ca4`, ENV016) from 2.16.0) the findings say which release they mean.
# A gate for something 2.16.0 or earlier ships answers "newer" for an unprobed
# runner, since the `==2.16.*` pin installs 2.16.0 (released 2026-12-03, tag
# `90c839560`). Main after the fork also reports 2.16.0 in version.py, so a
# main-only gate compares against "2.16.1". Three 2.16.0 bugs fixed there
# (edf3caa80) are gated that way: the plugin order (`372c89a1a`, AGT092), an
# unvalidated `Workflow(graph=)` (`2fbd38dfb`, AGT093) and the three-argument
# results manager (`0d3e18583`, AGT094, from 2.15.0).
ADK_MIN_SUPPORTED = "2.9"

# Model policy (see skills/agent-review/references/model-policy.md).
DEFAULT_MODEL = "gemini-flash-latest"
DEPRECATED_MODELS = ("gemini-2.0-flash", "gemini-2.5-flash")
