"""Stdlib-only helpers shared by the `adk` plugin's skill scripts.

Nothing in this package imports `google.adk`. Agent code is read with `ast`,
never executed, so every validator runs in any Python 3.10+ interpreter even
when the target project's virtualenv is missing or broken. Scripts that truly
need ADK shell out through :mod:`adk_skills.adk_subprocess`.
"""

__version__ = "0.1.0"

# The ADK release this plugin's rules were checked against.
ADK_TARGET = "2.15"

# The oldest release still expected to work. Everything the plugin does runs on
# 2.9 as well; where behaviour differs (the efficiency metrics, the
# `AgentEvaluator` zero-case error, skill lifecycles from 2.10, an optional
# rubric `text_property` and `adk run --state_file` from 2.12, the `adk eval` exit
# code and drive-qualified ids from 2.13, Enum members as tool arguments,
# `multi_run_config` and `adk eval --num_runs` / `--parallelism` from 2.14,
# pass@k / pass^k criteria, `tool_parameter_match`, `LlmAgent.max_parallel_workers`,
# the trajectory and judge fixes and `McpInstructionProvider(arguments=)` from
# 2.15) the findings say which release they mean. A gate for something 2.15.0
# ships answers "newer" for an unprobed runner, since that is the target.
ADK_MIN_SUPPORTED = "2.9"

# Model policy (see skills/agent-review/references/model-policy.md).
DEFAULT_MODEL = "gemini-flash-latest"
DEPRECATED_MODELS = ("gemini-2.0-flash", "gemini-2.5-flash")
