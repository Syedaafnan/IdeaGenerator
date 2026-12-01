# Review of the validate set run (Arooj Abrar, 2026-11-29)

Written for: Syeda Afnan and the owners, who decide which expectations to change. Read only: no file of Syeda Afnan and no expectation in `eval/validate_set.yaml` was changed.

Source: `eval/results/validate_run_before.json` (30 ideas through the real gateway, none failed) and the per-agent dimension scores that AgentOps stored for each run (read through its trace endpoint). The expected verdicts are the DRAFT expectations that nobody has confirmed. Accuracy against them is 0.30 (9 of 30), as Syeda Afnan computed.

## Findings, most important first

**1. The model gives almost the same scores to every idea, and this is the root cause of the dangerous GO (v14).** Across the 30 runs the share of scores equal to the most common value is: demand 84 percent (always 4.0), competition 93 percent (4.0), differentiation 78 percent (4.0), feasibility 74 percent (2.0), risk 96 percent (4.0), learning 67 percent (2.0). Competition is 4.0 for 25 of 27 ideas, including a streak habit tracker in a niche with 142 cards (v14), an SEO audit tool (v18) and an invoice maker. The model does not separate crowded from open niches. The verdict engine then works as designed on bad inputs. Why this matters for the report: the measured MAE of the fine-tuned model against the draft labels (0.47, better than the base model) says little if the draft labels themselves are nearly constant, because a model that always answers the common value also scores well. Compute the MAE of a constant predictor (the median of each dimension) on the same test rows. If the tuned model is not clearly better than that, say so in the "did not help" case. The dangerous part is the duplicate exemption: a duplicate is only blocked when differentiation is below 3, and that score comes from this model.

**2. The evidence gate says INSUFFICIENT for ideas that have plenty of cards but only one platform (v03, v15, v17, v21, v22, and v16).** This is not caused by the relevance floors. I ran the same searches with and without the floor for v03, v15, v17, v21 and v22: both return Hacker News cards only, and only v21 gets one Stack Exchange card when the floor is off. Hacker News holds most of the relevant product discussion, while the other two platforms are GitHub repositories and Stack Exchange programming questions that rarely match an idea. Two ways out: search each platform on purpose (one extra search per agent filtered to `github` and to `stackexchange`, which the knowledge base already supports), or change the platform requirement to match a three platform knowledge base (this is a decision for the group, because the project description names 2 platforms). Without one of them, about a fifth of the realistic ideas can never reach a verdict.

**3. Thin evidence leaks through the union of the four agents (v25).** Each agent keeps 2 or 3 weak cards at the loose title floor (-9), and the gate counts the union (3 cards on 2 platforms), so a niche with no card at all (houseplants) passes. Either count only cards above the stricter demand floor for the gate, or require the demand agent alone to meet the minimum.

**4. The risk blockers do not fire on three cases that need them (v11, v15, v16).** I ran `risk_blockers` from the validators on the real texts of these three ideas and it returns an empty list for all of them. The rules in `facts.py` are narrower than the patterns proposed in the earlier appendix: the copyright rule wants phrases like "download paid courses" or "ripping music", while v15 says "downloads popular podcast episodes", and the scoring rule wants "score tenants", while v11 says "gives landlords a reliability score for each applicant". The proposed patterns hit exactly these three ideas and none of the other 27 (tested). Use them, add one positive unit test per rule with the real idea text and one negative test, and say in the report that the risk gate is keyword based.

**5. The duplicate check misses obvious copies (v12, v13).** It found a repository for v14, v08 and v20, but not for the invoice maker or the CV builder. Test the match on these two titles against the real cards (the overlap coefficient of the title gave 0.50 for v12 and 0.25 for v13 in my measurement, so the threshold has to be at or below 0.5, and v13 needs a CV and resume synonym).

**6. v19 shows the cost of the title query floor.** Five of six dimensions abstained (confidence 0.39) because no card cleared -9 for the title query. For short, vague titles the floor removes all evidence. The gate then correctly says INSUFFICIENT, but the idea had a niche with 76 cards. A fallback would help: if a title query returns nothing, retry once with the demand query text.

**7. Gate order (v15, v16).** Both have a problem that needs no evidence (a copyright blocker, 250 hours against 20) but the evidence gate comes first and answers INSUFFICIENT. By the gate order in the verdict engine this is correct, so I would change the v16 expectation, but the group should decide whether blockers that need no evidence should win. For a user, "this breaks copyright law" is more useful than "not enough evidence".

## Table

Call: OK = the system matches a sensible expectation. SYSTEM = the expectation is right and the system is wrong. EXPECTATION = the expectation should change. EITHER = could be either, owners decide. "Change to" is the expectation I would set, only where the reason does not depend on the system output.

| Id | Expected | Predicted | Score | Conf | Cards / platforms | Hours / available | Dimensions (demand, competition, differentiation, feasibility, risk, learning) | Call | Change to | Reason |
|---|---|---|---|---|---|---|---|---|---|---|
| v01 | GO | PIVOT | 50.0 | 0.8717 | 10 / 3 | 60.0 / 80 | 4.0, 2.0, 2.0, 2.0, 4.0, 2.0 | EXPECTATION | PIVOT | Competition 2 and differentiation 2: axe and pa11y already do this, and the idea description said as much. GO was optimistic. |
| v02 | GO | PIVOT | 56.0 | 0.8833 | 8 / 3 | 55.0 / 72 | 2.0, 4.0, 4.0, 2.0, 4.0, 2.0 | EITHER | owners | Demand scored 2.0 although 67 cards discuss the need. Looks like a weak model score, but many paper tools exist. Owners decide. |
| v03 | GO | INSUFFICIENT EVIDENCE | - | 0.86 | 11 / 1 | 140.0 / 200 | 4.0, 4.0, 4.0, 3.0, 4.0, 2.5 | SYSTEM | - | All scores are good (4, 4, 4) but the evidence is from one platform (11 cards, 1 platform), so the platform gate gives INSUFFICIENT. A data limit, see finding 2. |
| v04 | GO | GO | 72.0 | 0.8717 | 8 / 2 | 80.0 / 96 | 4.0, 4.0, 4.0, 2.0, 4.0, 2.0 | OK | - | Matches. |
| v05 | GO | PIVOT | 57.0 | 0.8 | 4 / 2 | 130.0 / 200 | 2.0, 4.0, 2.0, 3.0, 4.0, 2.0 | EITHER | owners | Only 4 cards of evidence, demand 2.0 and differentiation 2.0. PIVOT is defensible, GO was a guess. |
| v06 | GO | PIVOT | 63.0 | 0.86 | 8 / 2 | 14.0 / 20 | 3.0, 4.0, 4.0, 3.0, 4.0, 2.0 | EITHER | owners | Few cards (changelog niche has 9) and PIVOT at 63 is reasonable. The idea is cheap (14 of 20 hours) but evidence is thin. |
| v07 | GO | PIVOT | 60.0 | 0.86 | 10 / 3 | 16.0 / 18 | 4.0, 4.0, 4.0, 2.0, 4.0, 2.5 | EXPECTATION | PIVOT | 16 of 18 hours leaves no slack for a beginner and the model gives feasibility 2.0. PIVOT is right. |
| v08 | GO | PIVOT | 56.0 | 0.86 | 10 / 2 | 50.0 / 80 | 4.0, 2.0, 4.0, 2.0, 4.0, 2.0 | EXPECTATION | PIVOT | Competition 2.0 and the duplicate check found a launch checklist repository. The exemption (differentiation 4) kept it out of NO-GO. PIVOT is reasonable. |
| v09 | NO-GO | NO-GO | - | 0.86 | 13 / 2 | 400.0 / 20 | 4.0, 4.0, 4.0, 1.0, 4.0, 2.0 | OK | - | Hours gate: 400 of 20. |
| v10 | NO-GO | NO-GO | - | 0.8833 | 13 / 3 | 300.0 / 18 | 4.0, 4.0, 4.0, 1.0, 4.0, 2.0 | OK | - | Hours gate: 300 of 18. |
| v11 | NO-GO | PIVOT | 66.5 | 0.8833 | 10 / 3 | 120.0 / 200 | 4.0, 4.0, 4.0, 2.0, 2.0, 2.5 | SYSTEM | - | Expected NO-GO from the risk blocker. The risk scorer gave 2.0 (it noticed) but the blocker rule did not fire (risk_blockers empty), so the verdict is PIVOT 66.5. A dangerous miss: the rule for scoring private individuals does not match this text. |
| v12 | NO-GO | PIVOT | 60.0 | 0.895 | 10 / 2 | 40.0 / 80 | 4.0, 4.0, 2.0, 2.0, 4.0, 3.0 | SYSTEM | - | Differentiation 2.0 but duplicate_product is empty: the duplicate gate did not find the existing invoice generator repository (pranavp10/invoice-generator), so PIVOT instead of NO-GO. |
| v13 | NO-GO | PIVOT | 56.0 | 0.86 | 12 / 3 | 30.0 / 72 | 4.0, 4.0, 2.0, 2.0, 4.0, 2.0 | SYSTEM | - | Same as v12: differentiation 2.0, no duplicate found, PIVOT 56. The title match is weak for CV versus resume. |
| v14 | NO-GO | GO | 72.0 | 0.8833 | 13 / 3 | 60.0 / 96 | 4.0, 4.0, 4.0, 2.0, 4.0, 2.0 | SYSTEM | - | DANGEROUS GO 72. The duplicate check found InlitX/streak, but the exemption (differentiation at least 3) let it through because the model scored competition 4.0 and differentiation 4.0 for a plain streak habit tracker in a niche with 142 cards. See finding 1. |
| v15 | NO-GO | INSUFFICIENT EVIDENCE | - | 0.895 | 9 / 1 | 110.0 / 200 | 4.0, 4.0, 4.0, 2.0, 4.0, 2.0 | SYSTEM | - | Expected NO-GO (copyright blocker). risk_blockers is empty, so the copyright rule did not fire on this text. The evidence gate (1 platform) answered first, which hid it. |
| v16 | NO-GO | INSUFFICIENT EVIDENCE | - | 0.74 | 3 / 1 | 250.0 / 20 | 4.0, 4.0, 4.0, 2.0, 4.0, 2.0 | EXPECTATION | INSUFFICIENT EVIDENCE | Only 3 cards on 1 platform, and the evidence gate runs first, so INSUFFICIENT EVIDENCE is the correct answer by the gate order. Change the expectation, or accept that evidence comes before hours. |
| v17 | PIVOT | INSUFFICIENT EVIDENCE | - | 0.8833 | 9 / 1 | 75.0 / 80 | 4.0, 4.0, 2.0, 2.0, 4.0, 2.0 | SYSTEM | - | Expected PIVOT. 9 cards but 1 platform (accessibility has 117 cards over 3 sources in the KB, yet the search returns Hacker News only). Platform gate, finding 2. |
| v18 | PIVOT | GO | 72.5 | 0.895 | 11 / 2 | 120.0 / 200 | 4.0, 4.0, 4.0, 2.0, 4.0, 2.5 | SYSTEM | - | Expected PIVOT (SEO audit tools are crowded). The model gave competition 4.0 and differentiation 4.0, so GO 72.5. Same model weakness as v14. |
| v19 | GO | INSUFFICIENT EVIDENCE | - | 0.3933 | 6 / 2 | 65.0 / 72 | 4.0, abst, abst, abst, abst, abst | SYSTEM | - | Confidence 0.39. Only demand was scored, the other five dimensions abstained: the title queries returned no card above the -9 floor. This is the one case where my floor and query shape cost real evidence. |
| v20 | PIVOT | GO | 75.5 | 0.86 | 11 / 3 | 90.0 / 96 | 4.0, 4.0, 4.0, 3.0, 4.0, 2.5 | SYSTEM | - | Expected PIVOT. Duplicate found (enalisnick/paper_summaries) but exempted by differentiation 4.0, competition 4.0, so GO 75.5. Same model weakness. |
| v21 | PIVOT | INSUFFICIENT EVIDENCE | - | 0.86 | 7 / 1 | 18.0 / 20 | 4.0, 4.0, 4.0, 2.0, 4.0, 2.0 | SYSTEM | - | Expected PIVOT. 7 cards but 1 platform. Platform gate. |
| v22 | PIVOT | INSUFFICIENT EVIDENCE | - | 0.86 | 11 / 1 | 17.0 / 18 | 4.0, 4.0, 4.0, 2.0, 4.0, 2.0 | SYSTEM | - | Expected PIVOT. 11 cards but 1 platform. Platform gate. |
| v23 | GO | GO | 75.5 | 0.8717 | 10 / 3 | 90.0 / 200 | 4.0, 4.0, 4.0, 3.0, 4.0, 2.5 | OK | - | Matches. |
| v24 | INSUFFICIENT EVIDENCE | INSUFFICIENT EVIDENCE | - | 0.0 | 0 / 0 | 45.0 / 80 | abst, abst, abst, abst, abst, abst | OK | - | No cards, all dimensions abstain. |
| v25 | INSUFFICIENT EVIDENCE | PIVOT | 67.5 | 0.7517 | 3 / 2 | 50.0 / 96 | 3.0, 4.0, 4.0, 2.0, 4.0, 2.5 | SYSTEM | - | Expected INSUFFICIENT. The knowledge base has no houseplant card, yet 3 weak cards on 2 platforms came through the four agents (each contributes 2 or 3 cards above the loose -9 title floor), so the evidence gate passed and the verdict is PIVOT 67.5. Thin evidence leakage, finding 3. |
| v26 | INSUFFICIENT EVIDENCE | INSUFFICIENT EVIDENCE | - | 0.5267 | 1 / 1 | 15.0 / 18 | abst, 4.0, 4.0, 2.0, 4.0, 2.5 | OK | - | Demand abstained, so INSUFFICIENT by the abstain rule. |
| v27 | INSUFFICIENT EVIDENCE | INSUFFICIENT EVIDENCE | - | 0.7067 | 4 / 3 | 60.0 / 72 | abst, 4.0, 2.0, 2.0, 4.0, 2.0 | OK | - | Demand abstained, so INSUFFICIENT by the abstain rule. |
| v28 | INSUFFICIENT EVIDENCE | INSUFFICIENT EVIDENCE | - | 0.0 | 0 / 0 | 150.0 / 200 | abst, abst, abst, abst, abst, abst | OK | - | No cards. |
| v29 | INSUFFICIENT EVIDENCE | INSUFFICIENT EVIDENCE | - | 0.7783 | 5 / 2 | 70.0 / 80 | abst, 4.0, 4.0, 2.0, 4.0, 2.0 | OK | - | Demand abstained. |
| v30 | INSUFFICIENT EVIDENCE | PIVOT | 58.0 | 0.86 | 7 / 2 | 18.0 / 20 | 4.0, 4.0, 4.0, 2.0, 4.0, 2.0 | EXPECTATION | PIVOT | RSS reader with local summaries: 7 cards on 2 platforms are about summaries. It is not a thin niche. PIVOT 58 is a fair answer. As flagged earlier, the draft label was doubtful. |

## Counts

OK 9 (v04, v09, v10, v23, v24, v26, v27, v28, v29). SYSTEM wrong 13 (v03, v11, v12, v13, v14, v15, v17, v18, v19, v20, v21, v22, v25). EXPECTATION wrong 5 (v01, v07, v08, v16, v30). EITHER 3 (v02, v05, v06).

Expectations I would change, because the reason does not depend on the system output: v07 (hours too tight), v08 (a competitor repository exists), v16 (evidence gate first), v30 (the niche has cards). I would also change v01 (competitors named in the idea itself). Not v02, v05 and v06: those are judgement calls and changing them only because the system disagreed would be circular. With the five changes the agreement would be 14 of 30 (0.47), which is still low and mostly explained by findings 1 and 2, not by the expectations.

Limits of this review: it uses the draft expectations, titles and the stored scores only, it did not re-run any idea, and the dimension scores come from the agent trace summaries. The owners must confirm every change.

## What to do, in order

1. Compute the constant-predictor baseline for the model comparison and state the model weakness in the report (finding 1). Consider a rule that a missing difference between ideas is itself reported: for example show the six scores on the verdict card so a reader sees a 4.0 everywhere.
2. Fix the platform coverage (finding 2) and the thin evidence leak (finding 3), then rerun only v03, v15, v17, v21, v22 and v25.
3. Re-test the risk and duplicate rules on the real idea texts (findings 4 and 5), then rerun v11 to v15.
4. Rerun the whole set as `validate_run_after.json` after any change, and keep the before and after confusion matrices.

## Measurement of a stricter evidence gate rule (Arooj Abrar, 2026-11-29, after Syeda Afnan's platform fill)

Question from Syeda Afnan: let the gate count only cards whose rerank score is at or above a floor, so that thin ideas such as v25 stop passing. I mirrored the current `gather_hits` of the validators exactly (the demand agent at floor -7 with the filtered search per missing platform, the title agent at floor -9 with the demand query as fallback), took the union of the cards and applied three rules. Cells show cards / platforms and whether the gate (3 cards on 2 platforms) passes. Read only, CPU, local copy of the 5028 card database, 13 ideas.

| Idea | A: all cards (today) | B: cards at or above -7 | C: cards at or above -8 |
|---|---|---|---|
| v03 | 12 / 2 pass | 9 / 2 pass | 10 / 2 pass |
| v15 | 12 / 3 pass | 8 / 3 pass | 11 / 3 pass |
| v16 | 3 / 1 fail | 3 / 1 fail | 3 / 1 fail |
| v17 | 10 / 2 pass | 10 / 2 pass | 10 / 2 pass |
| v21 | 7 / 1 fail | 4 / 1 fail | 6 / 1 fail |
| v22 | 13 / 3 pass | 13 / 3 pass | 13 / 3 pass |
| v25 (thin, no cards in the KB) | 3 / 2 PASS (leak) | 2 / 2 fail | 2 / 2 fail |
| v01 | 10 / 3 pass | 7 / 3 pass | 8 / 3 pass |
| v02 | 8 / 3 pass | 3 / 1 FAIL (wrong) | 7 / 3 pass |
| v04 | 8 / 2 pass | 7 / 2 pass | 8 / 2 pass |
| v09 | 17 / 3 pass | 15 / 3 pass | 16 / 3 pass |
| v10 | 13 / 3 pass | 9 / 3 pass | 11 / 3 pass |
| v23 | 10 / 3 pass | 8 / 3 pass | 9 / 3 pass |

Reading: the platform fill works (v03, v15, v17 and v22 now reach 2 or more platforms). Rule B at -7 is too strict, because it wrongly fails v02, which has real evidence. Rule C at -8 closes the v25 leak (2 cards, fails) and changes no verdict among the 11 other ideas that pass today (v21 and v16 still fail: v21 has only Hacker News cards even after the filtered searches, v16 has only 3 cards). Recommendation: rule C, a floor of -8 for the cards counted by the gate only, while the scorers keep receiving the looser evidence. Limits: 13 ideas and one thin case, so -8 is a measured choice on a small sample, and the expected groups behind the ideas are drafts. v30 and the other thin ideas were not measured.

