# Screenshot checklist

Every screenshot required by Project.pdf, Section 6, item 3. Save each as `NN-name.png` in this folder, fill in the caption (one line) and tick the box. The capturer is a suggestion based on who owns the part. Whoever has the evidence on screen takes it.

| # | File | What it must show | Caption (one line, TODO) | Captured by | Done |
|---|---|---|---|---|---|
| 01 | 01-protected-main.png | Branch protection rule on `main` (PRs only, required review, required check `all-checks`) | TODO | Syeda Afnan | [ ] |
| 02 | 02-pr-required-checks.png | A pull request page with the required checks listed and passing | A pull request with every required check green before the review from the other member. | Arooj Abrar | [ ] |
| 03 | 03-merge-conflict-pr.png | The deliberate merge conflict pull request and its resolution | TODO | Both (one each side) | [ ] |
| 04 | 04-actions-green.png | A green GitHub Actions run (`pr-checks`) | TODO | Syeda Afnan | [ ] |
| 05 | 05-actions-failing.png | A failing GitHub Actions run, with the failing step visible | TODO | Syeda Afnan | [ ] |
| 06 | 06-jenkins-green.png | A green Jenkins run (build, load into kind, apply, verify) | TODO | Syeda Afnan | [ ] |
| 07 | 07-jenkins-failing.png | A failing Jenkins run (for example a failed rollout) | TODO | Syeda Afnan | [ ] |
| 08 | 08-pods-running.png | `kubectl -n idea-validator get pods` with every pod Running and Ready | TODO | Syeda Afnan | [ ] |
| 09 | 09-rollout.png | `kubectl rollout status` of a new image | TODO | Syeda Afnan | [ ] |
| 10 | 10-rollback.png | A rollback (`kubectl rollout undo`) after a bad image | TODO | Syeda Afnan | [ ] |
| 11 | 11-networkpolicy-test.png | The NetworkPolicy checks from `k8s/README.md` (non-tools pod times out, `app=tools` pod works) | NetworkPolicy test: a pod without the tools label cannot reach the internet, the tools pod can (7 checks, all as expected). | Arooj Abrar | [ ] |
| 12 | 12-ui-profile.png | The profile page (goal, hours, weeks, skills) and its version | Profile page: goal, weekly hours, weeks and skills, saved as version 2. | Arooj Abrar | [ ] |
| 13 | 13-ui-discover.png | Discover results with evidence and the live agent view | Discover results with evidence, competitors and the live agent view of the steps. | Arooj Abrar | [ ] |
| 14 | 14-ui-verdict-card.png | A verdict card with score, confidence, dimensions and evidence ids | Verdict card: PIVOT 66.0 with the six scores, evidence ids and the weakest dimension. | Arooj Abrar | [ ] |
| 15 | 15-ui-challenge.png | The challenge flow with accepted and discarded objections | Challenge: an objection backed by evidence is accepted and lowers the score from 66.0 to 64.5. | Arooj Abrar | [ ] |
| 16 | 16-ui-whatif-v2.png | What-if result and the idea saved as version 2 | What-if: the card shows the smallest change that flips the verdict, and the edited idea is saved as version 2. | Arooj Abrar | [ ] |
| 17 | 17-ui-insufficient-evidence.png | An INSUFFICIENT EVIDENCE result with the explanation of what is missing | INSUFFICIENT EVIDENCE: the gate failed with 0 sources on 0 platforms (needs 3 on 2), explained to the student. | Arooj Abrar | [ ] |
| 18 | 18-trace.png | One trace with inputs, outputs and the replay command (M13) | TODO | Syeda Afnan | [ ] |
| 19 | 19-dashboard.png | The AgenticOps dashboard | TODO | Syeda Afnan | [ ] |
| 20 | 20-drift-report.png | A drift report (PSI) | TODO | Syeda Afnan | [ ] |
| 21 | 21-retrieval-result.png | Output of `eval/retrieval_eval.py eval` (recall at 5 and MRR per method) after the labels are human checked | Retrieval evaluation: recall, precision and MRR for vector, text, hybrid and hybrid plus rerank on the 24 labelled queries. | Arooj Abrar | [ ] |
| 22 | 22-finetune-comparison.png | The fine-tuning comparison table (base, fine-tuned, hosted) | TODO | Syeda Afnan | [ ] |

## Rules

- Take the failing runs on purpose and from a real failure, not an edited page.
- Hide tokens and keys. Check each image for secrets before it goes into the report.
- Screenshots do not count toward the 10 page limit, but each needs its one-line caption in the report appendix.
- Keep the capture order stable, so the report can refer to the numbers.

## Status on 2026-11-29 (Arooj Abrar)

Can be taken now, once Chrome with the Claude extension is connected (the browser tools were not available, so none of these is taken yet): 12 profile, 14 verdict card, 15 challenge, 17 INSUFFICIENT EVIDENCE (the aquarium idea gives it in about 100 seconds), 13 Discover (slow: it validates several ideas, one at a time on the GPU).

Possible now without a browser, by a terminal screenshot: 21 retrieval result (`eval/retrieval_eval.py eval`, numbers are in the report), 11 NetworkPolicy test (output saved in `docs/evidence/networkpolicy-test.txt`), 08 pods running (`kubectl -n idea-validator get pods`).

Waiting for the gateway and ui image rebuild by Syeda Afnan: 16 version 2 (needs the save to history and the idea id reuse), and a useful History and Compare view (they were empty before the fix; they are not on the required list but are in the UI plan).

Waiting for the repository and the remote: 01, 02, 03, 04, 05, 06, 07, 09, 10 (GitHub and Jenkins runs, rollout and rollback evidence exists in `docs/evidence/rollout-rollback.txt`). Syeda Afnan owns 18, 19, 20 and 22.

