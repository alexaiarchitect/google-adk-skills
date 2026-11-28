# Last plugin eval run

Claude Code 2.1.330; `claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 9 --threshold 0.8 --no-publish -j 2`; 456 s, USD 4.05, partial=False.

Aggregate: 8/10 cases at or above 0.8 with the plugin, overall score 0.80, mean with-minus-without delta +0.38.

| Case | with | without | delta | turns with/without | skill fired | failed graders (with) |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | 5/4 | yes | - |
| `analyze-results` | 0.0 | 1.0 | -1.0 | 5/6 | yes | criteria |
| `ci-setup` | 1.0 | 0.5 | +0.5 | 7/6 | yes | - |
| `create-edge-cases` | 1.0 | 0.67 | +0.33 | 8/7 | yes | - |
| `criteria-choice` | 1.0 | 0.0 | +1.0 | 6/4 | yes | - |
| `debug-loop` | 1.0 | 0.0 | +1.0 | 6/7 | yes | - |
| `evalset-validate` | 1.0 | 0.0 | +1.0 | 5/10 | yes | - |
| `pass-at-k` | 0.0 | 0.0 | +0.0 | 8/5 | yes | criteria |
| `routing-ambiguous` | 1.0 | 1.0 | +0.0 | 4/5 | yes | - |
| `simulation` | 1.0 | 0.0 | +1.0 | 12/10 | yes | - |

## Reading it

- Delta zero with both arms passing: `agent-review-drift` and `routing-ambiguous`. The base model satisfies the criteria grader there too; the plugin's contribution is the deterministic script run, which only a script-use grader measures.
- Delta zero with both arms below 0.8: `pass-at-k`. The plugin did not change the outcome; read the failed graders below.
- The plugin lifts the score on `ci-setup` (0.5 to 1.0), `create-edge-cases` (0.67 to 1.0), `criteria-choice` (0.0 to 1.0), `debug-loop` (0.0 to 1.0), `evalset-validate` (0.0 to 1.0) and `simulation` (0.0 to 1.0).
- The plugin arm scores lower on `analyze-results` (1.0 without, 0.0 with); check whether that is one judge vote before changing a skill.
- `analyze-results` is below 0.8 with the plugin (0.0): failed graders criteria.
- `pass-at-k` is below 0.8 with the plugin (0.0): failed graders criteria.

## Compared with the previous run

| Case | with before | with now | change | without before | without now | change |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | 1.0 | 1.0 | +0.0 |
| `analyze-results` | 1.0 | 0.0 | -1.0 | 1.0 | 1.0 | +0.0 |
| `ci-setup` | 1.0 | 1.0 | +0.0 | 0.5 | 0.5 | +0.0 |
| `create-edge-cases` | 1.0 | 1.0 | +0.0 | 1.0 | 0.67 | -0.33 |
| `criteria-choice` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |
| `debug-loop` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |
| `evalset-validate` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |
| `pass-at-k` | 1.0 | 0.0 | -1.0 | 0.0 | 0.0 | +0.0 |
| `routing-ambiguous` | 1.0 | 1.0 | +0.0 | 0.0 | 1.0 | +1.0 |
| `simulation` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |

`analyze-results` and `pass-at-k` scored lower. A single run per arm moves with one judge vote, so treat a 0.5 step as a prompt to rerun, not a verdict.

## Rerun of analyze-results (no skill change)

`claude plugin eval . --case analyze-results --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 1 --threshold 0.8 --no-publish -j 2`; 45 s, USD 0.37, partial=False.

| Case | run scores | failed graders per run |
|---|---|---|
| `analyze-results` | 1.0 | - |

## Rerun of pass-at-k (no skill change)

`claude plugin eval . --case pass-at-k --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 1 --threshold 0.8 --no-publish -j 2`; 36 s, USD 0.32, partial=False.

| Case | run scores | failed graders per run |
|---|---|---|
| `pass-at-k` | 1.0 | - |

Results JSON and HTML stay outside the repository (`evals/results/` is gitignored); rerun the command above to refresh this file.
