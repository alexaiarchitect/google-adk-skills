# Last plugin eval run

Claude Code 2.1.349; `claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation none --max-cost-usd 9 --threshold 0.8 --no-publish -j 2`; 208 s, USD 2.16, partial=False.

Aggregate: 9/10 cases at or above 0.8 with the plugin, overall score 0.95.

| Case | with | without | delta | turns with/without | skill fired | failed graders (with) |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | - | - | 5/- | yes | - |
| `analyze-results` | 1.0 | - | - | 4/- | yes | - |
| `ci-setup` | 1.0 | - | - | 7/- | yes | - |
| `create-edge-cases` | 1.0 | - | - | 8/- | yes | - |
| `criteria-choice` | 1.0 | - | - | 6/- | yes | - |
| `debug-loop` | 0.5 | - | - | 5/- | yes | criteria |
| `evalset-validate` | 1.0 | - | - | 5/- | yes | - |
| `pass-at-k` | 1.0 | - | - | 8/- | yes | - |
| `routing-ambiguous` | 1.0 | - | - | 4/- | yes | - |
| `simulation` | 1.0 | - | - | 15/- | yes | - |

## Reading it

- `debug-loop` is below 0.8 with the plugin (0.5): failed graders criteria.

## Compared with the previous run

| Case | with before | with now | change | without before | without now | change |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | - | - | - |
| `analyze-results` | 1.0 | 1.0 | +0.0 | - | - | - |
| `ci-setup` | 1.0 | 1.0 | +0.0 | - | - | - |
| `create-edge-cases` | 1.0 | 1.0 | +0.0 | - | - | - |
| `criteria-choice` | 1.0 | 1.0 | +0.0 | - | - | - |
| `debug-loop` | 1.0 | 0.5 | -0.5 | - | - | - |
| `evalset-validate` | 1.0 | 1.0 | +0.0 | - | - | - |
| `pass-at-k` | 1.0 | 1.0 | +0.0 | - | - | - |
| `routing-ambiguous` | 1.0 | 1.0 | +0.0 | - | - | - |
| `simulation` | 1.0 | 1.0 | +0.0 | - | - | - |

`debug-loop` scored lower. A single run per arm moves with one judge vote, so treat a 0.5 step as a prompt to rerun, not a verdict.

## Rerun of `debug-loop` after the fix

The first run's judge votes on `debug-loop` were split (fail, pass, fail). Between the two runs the trace analyzer's loop advice (`lib/adk_skills/trajectory.py`) and the `agent-debug` SKILL.md table were brought in line with `failure-shapes.md`: the retry limit goes in a `before_tool_callback`, and a limit written only in the instruction is a stopgap. The rerun's votes were unanimous.

`claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation none --max-cost-usd 2 --threshold 0.8 --no-publish --case debug-loop`; 37 s, USD 0.21, partial=False.

| Case | run scores | failed graders per run |
|---|---|---|
| `debug-loop` | 1.0 | - |

Results JSON and HTML stay outside the repository (`evals/results/` is gitignored); rerun the command above to refresh this file.
