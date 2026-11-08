# Last plugin eval run

Claude Code 2.1.322; `claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 10 --threshold 0.8 --no-publish -j 2`; 547 s, USD 4.27, partial=False.

Aggregate: 8/10 cases at or above 0.8 with the plugin, overall score 0.80, mean with-minus-without delta +0.48.

| Case | with | without | delta | turns with/without | skill fired | failed graders (with) |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | 5/3 | yes | - |
| `analyze-results` | 1.0 | 1.0 | +0.0 | 5/9 | yes | - |
| `ci-setup` | 1.0 | 0.5 | +0.5 | 9/6 | yes | - |
| `create-edge-cases` | 1.0 | 0.67 | +0.33 | 8/8 | yes | - |
| `criteria-choice` | 1.0 | 0.0 | +1.0 | 7/5 | yes | - |
| `debug-loop` | 1.0 | 0.0 | +1.0 | 8/9 | yes | - |
| `evalset-validate` | 1.0 | 0.0 | +1.0 | 5/6 | yes | - |
| `pass-at-k` | 0.0 | 0.0 | +0.0 | 8/5 | yes | criteria |
| `routing-ambiguous` | 0.0 | 0.0 | +0.0 | 4/5 | yes | criteria |
| `simulation` | 1.0 | 0.0 | +1.0 | 16/11 | yes | - |

## Reading it

- Delta zero with both arms passing: `agent-review-drift` and `analyze-results`. The base model satisfies the criteria grader there too; the plugin's contribution is the deterministic script run, which only a script-use grader measures.
- Delta zero with both arms below 0.8: `pass-at-k` and `routing-ambiguous`. The plugin did not change the outcome; read the failed graders below.
- The plugin lifts the score on `ci-setup` (0.5 to 1.0), `create-edge-cases` (0.67 to 1.0), `criteria-choice` (0.0 to 1.0), `debug-loop` (0.0 to 1.0), `evalset-validate` (0.0 to 1.0) and `simulation` (0.0 to 1.0).
- `pass-at-k` is below 0.8 with the plugin (0.0): failed graders criteria.
- `routing-ambiguous` is below 0.8 with the plugin (0.0): failed graders criteria.

## Compared with the previous run

| Case | with before | with now | change | without before | without now | change |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | 1.0 | 1.0 | +0.0 |
| `analyze-results` | 1.0 | 1.0 | +0.0 | 1.0 | 1.0 | +0.0 |
| `ci-setup` | 1.0 | 1.0 | +0.0 | 0.5 | 0.5 | +0.0 |
| `create-edge-cases` | 1.0 | 1.0 | +0.0 | 1.0 | 0.67 | -0.33 |
| `criteria-choice` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |
| `debug-loop` | 0.0 | 1.0 | +1.0 | 0.0 | 0.0 | +0.0 |
| `evalset-validate` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |
| `pass-at-k` | 1.0 | 0.0 | -1.0 | 0.0 | 0.0 | +0.0 |
| `routing-ambiguous` | 1.0 | 0.0 | -1.0 | 0.0 | 0.0 | +0.0 |
| `simulation` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |

With the plugin, `debug-loop` scored higher than last time; `pass-at-k` and `routing-ambiguous` scored lower. A single run per arm moves with one judge vote, so treat a 0.5 step as a prompt to rerun, not a verdict.

## Targeted rerun after the checklist fix (routing-ambiguous)

`claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 3 --threshold 0.8 --no-publish -j 2 --case routing-ambiguous`; 42 s, USD 0.28, partial=False.

| Case | run scores | failed graders per run |
|---|---|---|
| `routing-ambiguous` | 1.0 | - |

## Targeted rerun after the checklist fix (pass-at-k)

`claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 3 --threshold 0.8 --no-publish -j 2 --case pass-at-k`; 33 s, USD 0.31, partial=False.

| Case | run scores | failed graders per run |
|---|---|---|
| `pass-at-k` | 1.0 | - |

Results JSON and HTML stay outside the repository (`evals/results/` is gitignored); rerun the command above to refresh this file.
