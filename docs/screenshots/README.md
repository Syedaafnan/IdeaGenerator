# Screenshot checklist

Every screenshot required by Project.pdf, Section 6, item 3. Save each as `NN-name.png` in this folder, fill in the caption (one line) and tick the box. The capturer is a suggestion based on who owns the part. Whoever has the evidence on screen takes it.

| # | File | What it must show | Caption | Captured by | Done |
|---|---|---|---|---|---|
| 01 | 01-protected-main.png | Branch protection rule on `main` (PRs only, required review, required check `all-checks`) | Branch protection on main: pull requests only, one approving review, required check all-checks, no force push. | Syeda Afnan | [x] |
| 02 | 02-pr-required-checks.png | A pull request page with the required checks listed and passing | PR #19: every required check green (lint, retrieval gate, manifest validation, type checks, tests, image scans, all-checks). | Arooj Abrar | [x] |
| 03 | 03a-merge-conflict.png, 03b-conflict-markers.png, 03c-conflict-resolved.png | The deliberate merge conflict pull request and its resolution | PR #10: the deliberate conflict on docs/ai-usage-log.md, its conflict markers, and the resolved merge that keeps both rows. | Both (one each side) | [x] |
| 04 | 04-actions-green.png | A green GitHub Actions run (`pr-checks`) | Actions run #23 for PR #19: every job green and all-checks passed in 1 m 51 s. | Syeda Afnan | [x] |
| 05 | 05-actions-failing.png | A failing GitHub Actions run, with the failing step visible | Actions run #19 for PR #18: lint (ruff) failed, so all-checks failed and the merge stayed blocked until the fix. | Syeda Afnan | [x] |
| 06 | 06-jenkins-green.png | A green Jenkins run (build, load into kind, apply, verify) | Jenkins build #3: every deployment rolled out, c2d636d deployed to kind-idea/idea-validator, Finished: SUCCESS. | Syeda Afnan | [x] |
| 07 | 07-jenkins-failing.png | A failing Jenkins run (for example a failed rollout) | Jenkins build #2: Deploy failed because k8s/base had no kustomization yet, Verify was skipped and the post step rolled the deployments back. | Syeda Afnan | [x] |
| 08 | 08-pods-running.png | `kubectl -n idea-validator get pods` with every pod Running and Ready | Every pod Running and Ready on images tagged c2d636d after Jenkins build #3 (gateway at 2 replicas). | Syeda Afnan | [x] |
| 09 | 09-rollout.png | `kubectl rollout status` of a new image | Jenkins build #3, Verify rollout: rollout status of all 14 deployments, each successfully rolled out. | Syeda Afnan | [x] |
| 10 | 10-rollback.png | A rollback (`kubectl rollout undo`) after a bad image | verdict set to a missing image tag: the new pod stays in ImagePullBackOff while the old pod serves, rollout status times out, rollout undo restores idea/verdict:c2d636d. | Syeda Afnan | [x] |
| 11 | 11-networkpolicy-test.png | The NetworkPolicy checks from `k8s/README.md` (non-tools pod times out, `app=tools` pod works) | NetworkPolicy test: a pod without the tools label cannot reach the internet, the tools pod can (7 checks, all as expected). | Arooj Abrar | [x] |
| 12 | 12-ui-profile.png | The profile page (goal, hours, weeks, skills) and its version | Profile page: goal Portfolio, 10 hours a week for 12 weeks (about 120 hours), skills python and react, saved as version 2. | Arooj Abrar | [x] |
| 13 | 13-ui-discover.png | Discover results with evidence and the live agent view | Discover: the agent steps (input rail, ideation with 3 ideas, validate all, result) and ideas built from cited mentions with their verdicts (GO 71, PIVOT 66). | Arooj Abrar | [x] |
| 14 | 14-ui-verdict-card.png | A verdict card with score, confidence, dimensions and evidence ids | Verdict card for the WCAG checker idea: PIVOT, score 55.0, confidence 88 percent, gates passed, six scores with confidence and evidence ids, feasibility named as the weakest dimension. | Arooj Abrar | [x] |
| 15 | 15-ui-challenge.png | The challenge flow with accepted and discarded objections | Challenge: an objection on Differentiation that uses the words of its cited evidence (AccessiGuard) is accepted (1 accepted, 0 discarded) and the score drops from 55.0 to 53.5. A vague objection without those words is discarded (checked against the live critic). | Arooj Abrar | [x] |
| 16 | 16a-ui-whatif.png, 16b-ui-version.png | What-if result and the idea saved as version 2 | What-if: raising Feasibility from 1 to 4 would give 70.0 and GO (16a). The edited idea is scored again and saved to history as a new version (version 6 after earlier saves), with its own what-if (16b). | Arooj Abrar | [x] |
| 17 | 17-ui-insufficient-evidence.png | An INSUFFICIENT EVIDENCE result with the explanation of what is missing | INSUFFICIENT EVIDENCE for the WCAG idea: the feasibility scorer abstained because the estimated hours were missing, and the card says what is missing instead of guessing. | Arooj Abrar | [x] |
| 18 | 18-trace.png | One trace with inputs, outputs and the replay command (M13) | Trace of run-7475e06e8a (12 steps): raw steps with inputs, outputs, evidence ids and hashes, next to the replay view. | Syeda Afnan | [x] |
| 19 | 19-dashboard.png | The AgenticOps dashboard | AgenticOps dashboard: 86 runs, 975 steps, $0 spend with the local model, latency and errors per agent, recent runs. | Syeda Afnan | [x] |
| 20 | 20-drift-report.png | A drift report (PSI) | Drift report from the live /drift endpoint: training labels against model scores in the cluster, five dimensions major, learning moderate. | Syeda Afnan | [x] |
| 21 | 21-retrieval-result.png | Output of `eval/retrieval_eval.py eval` (recall at 5 and MRR per method) after the labels are human checked | Retrieval evaluation with the real models and the in-memory store (BM25 keywords) on 24 labelled queries: vector recall at 5 0.333 (MRR 0.951), hybrid 0.321, hybrid plus rerank 0.261. Labels are still drafts. | Arooj Abrar | [x] |
| 22 | 22-finetune-comparison.png | The fine-tuning comparison table (base, fine-tuned, hosted) | Fine-tuning comparison on 90 held out examples: fine-tuned MAE 0.472 against base 1.044 and hosted 1.354 (draft labels). | Syeda Afnan | [x] |

## Rules

- Take the failing runs on purpose and from a real failure, not an edited page.
- Hide tokens and keys. Check each image for secrets before it goes into the report.
- Screenshots do not count toward the 10 page limit, but each needs its one-line caption in the report appendix.
- Keep the capture order stable, so the report can refer to the numbers.

## Status on 2026-12-01

All 22 items have an image. 08, 09, 10, 11, 20, 21 and 22 are terminal output rendered to PNG from real commands run on the cluster and the repository. 14, 15 and 16 were retaken after the estimated hours were filled in, so the card shows a decided verdict with its what-if.
