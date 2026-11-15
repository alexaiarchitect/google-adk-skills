# Last plugin eval run

Claude Code 2.1.327; `claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 9 --threshold 0.8 --no-publish -j 2`; 483 s, USD 4.23, partial=False.

Aggregate: 10/10 cases at or above 0.8 with the plugin, overall score 1.00, mean with-minus-without delta +0.65.

| Case | with | without | delta | turns with/without | skill fired | failed graders (with) |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | 5/3 | yes | - |
| `analyze-results` | 1.0 | 1.0 | +0.0 | 5/6 | yes | - |
| `ci-setup` | 1.0 | 0.5 | +0.5 | 7/7 | yes | - |
| `create-edge-cases` | 1.0 | 1.0 | +0.0 | 8/5 | yes | - |
| `criteria-choice` | 1.0 | 0.0 | +1.0 | 7/4 | yes | - |
| `debug-loop` | 1.0 | 0.0 | +1.0 | 7/5 | yes | - |
| `evalset-validate` | 1.0 | 0.0 | +1.0 | 6/5 | yes | - |
| `pass-at-k` | 1.0 | 0.0 | +1.0 | 8/5 | yes | - |
| `routing-ambiguous` | 1.0 | 0.0 | +1.0 | 4/4 | yes | - |
| `simulation` | 1.0 | 0.0 | +1.0 | 15/12 | yes | - |

## Reading it

- Delta zero with both arms passing: `agent-review-drift`, `analyze-results` and `create-edge-cases`. The base model satisfies the criteria grader there too; the plugin's contribution is the deterministic script run, which only a script-use grader measures.
- The plugin lifts the score on `ci-setup` (0.5 to 1.0), `criteria-choice` (0.0 to 1.0), `debug-loop` (0.0 to 1.0), `evalset-validate` (0.0 to 1.0), `pass-at-k` (0.0 to 1.0), `routing-ambiguous` (0.0 to 1.0) and `simulation` (0.0 to 1.0).

## Compared with the previous run

| Case | with before | with now | change | without before | without now | change |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | 1.0 | 1.0 | +0.0 |
| `analyze-results` | 1.0 | 1.0 | +0.0 | 1.0 | 1.0 | +0.0 |
| `ci-setup` | 1.0 | 1.0 | +0.0 | 0.5 | 0.5 | +0.0 |
| `create-edge-cases` | 1.0 | 1.0 | +0.0 | 0.67 | 1.0 | +0.33 |
| `criteria-choice` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |
| `debug-loop` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |
| `evalset-validate` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |
| `pass-at-k` | 0.0 | 1.0 | +1.0 | 0.0 | 0.0 | +0.0 |
| `routing-ambiguous` | 0.0 | 1.0 | +1.0 | 0.0 | 0.0 | +0.0 |
| `simulation` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |

With the plugin, `pass-at-k` and `routing-ambiguous` scored higher than last time. A single run per arm moves with one judge vote, so treat a 0.5 step as a prompt to rerun, not a verdict.

Results JSON and HTML stay outside the repository (`evals/results/` is gitignored); rerun the command above to refresh this file.
