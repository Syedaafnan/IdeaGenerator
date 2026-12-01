# Idea Generator with Go / No-Go: project report

CS4032 semester project. Group of 2. Syeda Afnan (24i3089) and Arooj Abrar (24i3170).

Length budget: at most 10 pages as PDF, screenshots not counted. Numbers marked DRAFT come from labels that were not checked by hand (training labels, expected verdicts of the validation set, retrieval relevance labels).

## 1. Summary and changes from the given architecture

The system has two modes on Kubernetes. Discover proposes ideas that fit a student profile. Validate returns GO, PIVOT, NO-GO or INSUFFICIENT EVIDENCE for one idea. The verdict is produced by plain code (M11). Language models only give evidence-backed dimension scores, and a score with no evidence id is replaced by an abstention.

Changes from the architecture in the project description:

| Change | Why |
|---|---|
| Idea Generator agents (M8), Niche Analyst (M7) and Critic (M12) are deterministic code, not language model agents | Repeatable and testable. Text written by a model can be added later behind the same API, with evidence ids kept |
| Abstain rule: any abstained dimension gives INSUFFICIENT EVIDENCE | The description is silent on this case. Recorded in the verdict README |
| Short evidence references (E1 to E6) in scorer prompts | A 1.5B model mangled long ids. The scorer maps them back to real evidence ids |
| Three key-free sources (Hacker News, GitHub, Stack Exchange) | Reddit and Product Hunt need tokens. Connectors for both exist and are skipped when the token is missing |
| Qwen2.5-1.5B-Instruct with QLoRA, served by Ollama, hosted fallback only through M5 | Decision 0003. Only M5 may reach the internet, so the scorer calls `POST /llm/chat` on M5 and never Gemini directly |

## 2. Modules and architecture

![Architecture](architecture.svg)

Figure source: `make_architecture_figure.py` (regenerates `architecture.svg`). Text version:

```
Browser -> UI (M1, nginx) -> Gateway (M1) -> Orchestrator (M3) -> Validators (M9) -> Scorer (M10)
                                  |                |                    |
                                  v                v                    v
                             Profile (M2)     Verdict (M11)       Knowledge Base (M6) <- Analyst (M7)
                                               Critic (M12)             ^
                                               AgentOps (M13)           |
                              Ideation (M8) ............................+
Scouts (M4, CronJob) -> Tool Layer (M5, the only pod with internet) -> Hacker News, GitHub, Stack Exchange
Postgres (+ pgvector) and Redis serve M2, M6, M7 and the caches.
```

| Module | Folder | What it does (one line) |
|---|---|---|
| M11 Verdict Engine | services/verdict | Gates, weighted score, confidence, thresholds, challenge, sensitivity, what-if |
| M2 Profile, Session, Cache | services/profile | Users, versioned profiles and ideas, runs, verdict cache |
| M5 Tool Layer | services/tools | Allow-list, robots.txt, rate limit, cache, sanitiser, source connectors |
| M4 Scouts and ingestion | services/scouts, jobs/ingestion | Collects idea cards from 3 sources, dedupes, CronJob |
| M6 Knowledge Base | services/kb | pgvector, hybrid search, rerank, filters, evidence ids |
| M7 Niche and Trend Analyst | services/analyst | Niches, monthly series, trend labels, gap list |
| M8 Idea Generator | services/ideation | Ideator, Gap Analyst and Skeptic with a debate of at most 3 rounds |
| M12 Critic and Guardrails | services/critic | Claim check, injection rail, private data redaction, budget approval |
| M1 Gateway and UI | services/gateway, services/ui | Auth, rate limits, validation, SSE progress, verdict card, history, compare |
| M3 Orchestrator | services/orchestrator | Explicit state machine for Discover and Validate, retries, timeouts, budget stop and ask, evidence guard and claim check, per step traces |
| M9 Validation agents | services/validators | Four parallel agents (demand, competition, fit, risk) retrieve evidence and call the scorer, compute gate facts in code |
| M10 Scoring model | services/scorer, jobs/finetune | Fine-tuned Qwen2.5-1.5B served behind an OpenAI compatible API, schema checked output, hosted fallback through M5 |
| M13 AgenticOps | services/agentops | Traces with replay command, budgets with approval, registry, confusion matrix, drift (PSI), dashboard |

## 3. Verdict design (M11)

Gates run in this order and the first failure decides: evidence (at least 3 sources on at least 2 platforms, else INSUFFICIENT EVIDENCE), feasibility (estimated hours against weekly hours times weeks available, else NO-GO), risk blocker (NO-GO naming it), duplicate product (NO-GO unless Differentiation is at least 3).

Score is the weighted sum of six dimensions (0 to 5) divided by 5, so 0 to 100. Weights depend on the student's goal and each set adds to 100:

| Goal | Demand | Competition | Differentiation | Feasibility | Risk | Learning |
|---|---|---|---|---|---|---|
| startup | 25 | 20 | 20 | 15 | 15 | 5 |
| portfolio | 15 | 15 | 15 | 25 | 10 | 20 |
| course | 10 | 10 | 15 | 35 | 10 | 20 |

Thresholds (config version v1): GO at 70 or above, NO-GO below 50, PIVOT between, and PIVOT when any of the first five dimensions is below the floor of 1.5. Confidence is 0.7 times the mean dimension confidence plus 0.3 times min(1, sources / 5). Below 0.5 gives INSUFFICIENT EVIDENCE. Thresholds, weights and floors live in a ConfigMap, not in code.

Extra outputs: sensitivity (each weight moved by 20 percent up and down, the least confident score by 1) marks a GO as BORDERLINE when a small change flips it. What-if finds the smallest single dimension increase (steps of 0.5) that changes the verdict, and for a borderline GO it must give a stable GO. The challenge step lowers a score by 0.5 (at most 1.0 per dimension) for each objection M12 accepts with evidence.

Cache: verdicts are cached under a key of idea id, profile version and rubric version (M2), so a change of profile or rubric never serves an old answer.

Worked example (from the project description): Demand 3.5, Competition 2.0, Differentiation 3.0, Feasibility 4.0, Risk 3.5, Learning 4.5 with startup weights gives 70.5, which is GO. Lowering the Feasibility weight by 20 percent gives about 69.9 (PIVOT, shown as GO, BORDERLINE). Raising Competition from 2.0 to 3.0 gives 73.5 and stays above 70 under the same weight change, a stable GO. This case is tested separately in services/verdict/tests (106 tests in total). Note: the what-if search returns smaller changes than the description's Competition 2 to 3 example, because it looks for the smallest change.

Tuning results (30 idea validation set, DRAFT expected verdicts, run through the real gateway; files in `eval/results/`):

Before the fixes (accuracy 0.30, one dangerous GO v14, no missed GO):

| expected vs predicted | GO | PIVOT | NO-GO | INSUFFICIENT |
|---|---|---|---|---|
| GO | 2 | 6 | 0 | 2 |
| PIVOT | 2 | 0 | 0 | 3 |
| NO-GO | 1 | 3 | 2 | 2 |
| INSUFFICIENT EVIDENCE | 0 | 2 | 0 | 5 |

After the validator fixes (risk blockers, duplicate match, platform filtered searches, title fallback, evidence gate floor -8, record call) with the thresholds unchanged (accuracy 0.567, one dangerous GO v14, no missed GO; `compare_before_after_fixes.json` shows accuracy +0.267):

| expected vs predicted | GO | PIVOT | NO-GO | INSUFFICIENT |
|---|---|---|---|---|
| GO | 3 | 6 | 0 | 1 |
| PIVOT | 2 | 2 | 0 | 1 |
| NO-GO | 1 | 0 | 6 | 1 |
| INSUFFICIENT EVIDENCE | 0 | 1 | 0 | 6 |

What was and was not tuned: the thresholds stayed at the specification values (T_go 70, T_no 50, floor 1.5, weights per goal). The improvement comes from fixing the evidence and gate code, not from moving thresholds. We did NOT tune T_go to the draft labels: the expected verdicts are AI drafts that the two members have not yet confirmed, Arooj Abrar judged 5 of them wrong (v01, v07, v08, v16, v30) and 3 undecidable, and the scores of the ideas expected to be GO range from 50 to 75.5, so a lower T_go would fit the draft but overfit it. If the 5 expectations that Arooj Abrar judged wrong are set aside, 17 of the remaining 25 ideas match (0.68). This number depends on that judgement and must be confirmed by the owners before it is quoted.

The case where the system says GO but the draft says NO-GO (v14, a streak habit tracker with 142 cards in its niche) is the dangerous one: the duplicate check found the existing product, but the rule exempts an idea whose Differentiation score is 3 or more, and the model scores differentiation 4 for most ideas. The same idea edited by adding one feature and 10 hours flipped from GO 71.0 to NO-GO because the differentiation score fell from 4.0 to 2.0, so the gate works as designed but the model's differentiation score is unstable.

Remaining mismatches after the fixes: expected GO but PIVOT for v01, v02, v06, v07, v08, v19 (scores 50 to 65, the model is conservative), INSUFFICIENT EVIDENCE for v05, v16, v21 (only Hacker News cards or too few cards), and v18, v20 expected PIVOT but scored GO (72.5 and 75.5).

## 4. Knowledge base (M4, M5, M6, M7)

Sources and counts (snapshot `jobs/ingestion/snapshots/cards.jsonl`, collected 2026-11-28 through the Tool Layer with 0 query failures):

| Source | Platform | Cards |
|---|---|---|
| Hacker News (Algolia API) | hn | 2018 |
| GitHub (search API) | github | 1199 |
| Stack Exchange (API) | stackexchange | 1811 |
| Total unique cards | | 5028 |

The requirement was 1500 or more cards from 3 or more sources. Cards are deduplicated by id, content hash and normalised title. 89 percent of cards are older than a year and 4349 of 5028 have no niche, which is reported by `GET /coverage`. Official APIs are used first, robots.txt is honoured for non-API hosts, and no private data is stored (M12 redacts emails and phone numbers).

Retrieval (AI-checked labels, owners to confirm): 24 hand-written queries, 578 candidate cards pooled from all four methods, embeddings `BAAI/bge-small-en-v1.5`, reranker `Xenova/ms-marco-MiniLM-L-6-v2`. The relevance labels started as keyword rules and were then checked one by one against the candidate titles with AI help (55 labels removed, 17 added), so the comparison is not biased towards keyword search. Titles only were read, so the labels are an AI judgement that both members must confirm.

| Method | Recall at 5 | Precision at 5 | MRR |
|---|---|---|---|
| vector only | 0.333 | 0.875 | 0.951 |
| text only | 0.119 | 0.317 | 0.466 |
| hybrid (rank fusion) | 0.245 | 0.667 | 0.885 |
| hybrid plus rerank | 0.302 | 0.800 | 0.882 |

Honest reading: on these 24 queries hybrid search does NOT beat vector search alone. Rank fusion with the weak keyword list (queries are natural questions, and the keyword list matches any one word) pulls precision at 5 down from 0.875 to 0.667, and the reranker wins part of it back (0.800) without passing vector only. So the claim "hybrid is better" is not supported by our data, and the design decision records this. Likely next steps are to weight the keyword list lower or to use it only for exact product names, and to measure again. Recall at 5 is capped because most queries have 10 to 20 relevant cards, so 5 results cannot reach 1.0.

Rerun on 2026-12-01 for screenshot 21, with the same models and labels but the in-memory card store instead of Postgres: vector only gives the same numbers (0.333, 0.875, 0.951). The keyword methods differ because the in-memory store ranks keywords with BM25 instead of the Postgres `ts_rank_cd`: text only 0.245 / 0.617 / 0.762, hybrid 0.321 / 0.850 / 0.917, hybrid plus rerank 0.261 / 0.692 / 0.817. The conclusion is the same in both: no hybrid setting beats vector search alone.

Relevance floor (DRAFT, measured on a draft idea set): a nearest neighbour search always returns k cards, even for a niche with no cards, so the evidence gate could never fire. Search now drops cards below a floor on the cross encoder score (default -7, set per request). Vector cosine could not separate real from thin niches (thin queries reach 0.79, real ones start at 0.65), so the cross encoder is the signal. Measured on 23 draft ideas with cards and 7 thin ideas, the share of queries that keep at least 3 cards (what the gate needs) depends strongly on the query: the long description in the users' own words gives 0.78 against 0.14 for thin ideas at -7, a bare idea title gives 0.30 against 0.00 at -7 but 0.61 against 0.00 at -9, and the old keyword string with a feature list gives 0.17. We first guessed that shorter queries would be better and the measurement showed the opposite, so the demand agent sends the description and the other agents send the title with a looser floor. The expected groups are drafts and the sample is 30 ideas, so these numbers are indicative.

Guards in Discover: every card text passes the critic's evidence screen before an agent reads it, and the problem and each need of a surviving idea are checked against the evidence they cite. An unsupported need is removed and an unsupported problem drops the idea.

Analyst (M7): clusters the stored embeddings into 40 niches, labels trends (6 rising, 9 saturated, 25 insufficient data) and finds 21 gaps, 20 of which pass the evidence gate. Limit: about a dozen niches are plain programming questions from Stack Exchange.

Ideation (M8): ran end to end on the real cards and produced 5 ideas, each citing gap evidence ids; one was narrowed twice and kept at round 3. Limits: idea text is rule based and competitor matching is by keyword.

## 5. Fine-tuning

Data: 522 examples (87 ideas x six dimensions) with evidence retrieved from the knowledge base, draft labels from llama3.1:8b, split by whole topic into train 378 / val 54 / test 90 examples (63 / 9 / 15 ideas). 70 rows are given to the owners for hand checking (`data/to_check.csv`); the numbers below are DRAFT until `checked.jsonl` exists (0 of the 90 test rows were hand checked in this run).

Settings: LoRA (rank 16, alpha 32, all attention and MLP projections) on Qwen2.5-1.5B-Instruct in bf16, batch 1 with 16 accumulation steps, learning rate 2e-4 with cosine decay, 3 epochs, max length 1400 tokens, loss on the JSON reply only, RTX 4060 laptop GPU (8 GB), 1277 s. Validation loss 0.354, 0.331, 0.3255. The loss is computed only at the reply positions (full vocabulary logits for every prompt token overfilled the 8 GB card and slowed training about 5 times).

| Model | Examples | Hand checked | MAE | Within 1 point | Valid JSON | Real evidence ids | s per answer |
|---|---|---|---|---|---|---|---|
| Base Qwen2.5-1.5B | 90 | 0 | 1.044 | 0.722 | 1.00 | 1.00 | 4.83 |
| Fine-tuned (LoRA) | 90 | 0 | 0.472 | 0.844 | 1.00 | 1.00 | 8.97 (adapter not merged) |
| Constant predictor (train median per dimension: competition 4, demand 4, differentiation 4, feasibility 1, learning 2.5, risk 4) | 90 | 0 | 0.439 | 0.878 | n/a | n/a | 0 |
| Hosted (gemini-3.5-flash-lite, free tier) | 90 | 0 | 1.354 (1.394 penalised) | 0.544 | 0.99 | 0.98 | 3.63 |

Hosted per dimension MAE: competition 1.17, demand 1.30, differentiation 2.03, feasibility 1.33, learning 0.70, risk 1.61. The hosted model had to be changed twice because the free tier model names change and quotas ran out (gemini-3.8-flash and 3.7-flash returned 429 on all three keys, 2.5 and 2.0 flash are gone); gemini-3.5-flash-lite worked.

Per dimension MAE (15 test rows each), base vs fine-tuned: risk 2.70 vs 0.30, feasibility 1.73 vs 0.67, learning 0.47 vs 0.37, demand 0.33 vs 0.33, competition 0.83 vs 0.83, differentiation 0.20 vs 0.33.

Where tuning did not help: for competition and demand it changed nothing, and for differentiation it was slightly worse (0.20 to 0.33). The gain came almost entirely from the two dimensions the base model scored badly (risk and feasibility), which depend on rules the labeller applied consistently. Honest reading: a trivial constant predictor that always answers the training median of each dimension reaches an MAE of 0.439 and 0.878 within one point, which is slightly BETTER than the fine-tuned model (0.472, 0.844). The draft labels are nearly constant (for example risk is 4 in 12 of 15 test rows, differentiation is 4 in 12 of 15), so the MAE mostly measures whether a model guesses the common value. Fine-tuning clearly beat the base model (1.044) and the hosted model (1.354), but we cannot claim it learned to judge evidence better than the labeller's habit. In the cluster the model also gave nearly constant scores (the most common value was 4.0 in 84 to 96 percent of the 30 validation runs for demand, competition, differentiation and risk), which is why many verdicts were PIVOT.

Caveat: the truth is the draft labels of llama3.1:8b that the model was trained to imitate, so a lower MAE shows that it learned the labeller, not that the labels are right. The base model already produced valid JSON with real evidence ids every time, so tuning was not needed for format.

## 6. AgenticOps results

All of this ran on the kind cluster (evidence in `docs/evidence/`).

- Trace and replay: every step of a run (orchestrator steps, each validation agent, the scorer calls) is stored in AgentOps with timing, cost, evidence ids and an input hash. `GET /runs/{id}/replay` prints the run as a readable list and the replay command (for run `run-1a20229880`: 12 steps, for example `validators` 107 s, `demand_pain` 107 s, `competition_differentiation` 67 s). 41 runs were traced during the tests.
- Budget with stop and ask: a validation with a budget of $0.05 and an estimated cost of $0.07 stopped in the state `awaiting_approval` ("This step would cost about $0.07 and take the run to $0.07, $0.02 over the $0.05 budget. Approve to continue."), continued after the user approved, and ended with a verdict (`budget-approval-demo.json`). A $0.01 estimate against a $0.001 budget is refused outright, because the hard cap is three times the budget. Real spend is the sum of the costs in the traces: local model calls cost $0, hosted fallback calls carry a shadow price of $0.0005.
- Confusion matrix: the 30 idea validation set was run through the real gateway and sent to `/eval/confusion` (`eval/results/confusion_before.json`). Accuracy against the DRAFT expected verdicts is 0.30 before any tuning (see the tuning section). One dangerous GO (v14, expected NO-GO) and no missed GO.
- Drift report (PSI, `docs/evidence/drift-report.json`): the baseline is the score distribution of the training labels, the current data is the scores the model produced inside the cluster. All six dimensions drift: demand PSI 1.45, feasibility 1.38, differentiation 0.62, competition 0.55, risk 0.30 (all major, above 0.25) and learning 0.22 (moderate). The reason is the near constant model: in the cluster demand was 4 in 27 of 31 runs, competition 4 in 30 of 33, risk 4 in 31 of 32, feasibility 2 in 25 of 33. The report does not treat this as new data but as evidence that the model collapses to the common label.
- Registry: the rubrics are stored with versions and hashes (`/registry/rubric/...`), but the services read rubric versions from `RUBRIC_VERSION`, so the registry is a record, not a source (known limit).
- Dashboard: `docs/evidence/agentops-dashboard.html` (runs, steps, cost per agent, latency, errors). Take the screenshot from `kubectl -n idea-validator port-forward svc/agentops 18081:8000` and `/dashboard`.
- Claim check: the critic's claim check marked all 6 rationales of a run as unsupported, because the model paraphrases the evidence and the check is a word overlap. It is recorded and shown, but it does not change a score (known limit).

## 7. Platform

GitHub Actions (`.github/workflows/pr-checks.yml`) runs on every pull request: lint, type check and tests per service, image builds, and one aggregate job `all-checks` that is the single required check on the protected `main`. Jenkins (`Jenkinsfile`) polls the repository every 2 minutes (a GitHub webhook cannot reach a laptop), builds the images tagged with the commit SHA, loads them into the kind cluster, applies `k8s/base` with kustomize, waits for each rollout and runs `kubectl rollout undo` when a rollout fails. The kubeconfig is a Jenkins secret file credential. kind runs one control plane and one worker with Calico 3.28.2 so NetworkPolicy is enforced (decision 0001). Rollout and rollback (full output in `docs/evidence/rollout-rollback.txt`): setting the `ui` image to a tag that does not exist gave `ErrImagePull` on the new pod while the old pod kept serving (maxUnavailable 0), and `kubectl rollout undo deploy/ui` restored the working revision in seconds. Requests and limits were set from `kubectl top` after a real validation run (evidence in `docs/evidence/kubectl-top.txt`, metrics-server v0.7.2 with `--kubelet-insecure-tls` for kind, manifest kept in `k8s/addons/`): most services use 35 to 75 MiB, the knowledge base uses about 2.1 GiB because of the embedding and rerank models and was killed under four parallel searches at 1.5 GiB, so it has a 2 GiB request, a startup probe and probe timeouts of 5 s. Its limit was 4 GiB until 2026-12-01, when a Discover run (several validations searching at once) pushed it past 4 GiB: the kernel killed it (exit 137, memory cgroup out of memory) and ideation answered 502. The limit is now 6 GiB and the same Discover run finished in about 3.5 minutes without a restart.

Delivery runs on 2026-12-01: Jenkins build #2 failed on purpose at Deploy, because `main` did not have the kustomization yet; Verify was skipped and the post step ran `kubectl rollout undo` on every deployment. After the Kubernetes wiring was merged, build #3 built and loaded all 14 images tagged `c2d636d`, applied `k8s/base` and saw all 14 rollouts finish, in about 6 minutes. A second rollback test set `verdict` to a missing tag: the new pod stayed in `ImagePullBackOff`, the old pod kept serving, and `kubectl rollout undo` restored `idea/verdict:c2d636d`.

Arooj Abrar's parts: every service has requests and limits, probes on `/health` and `/ready`, runs as a non-root user with a read-only root file system and dropped capabilities (manifests in k8s/base/services, validated by `kubectl kustomize`). NetworkPolicy: default deny, DNS and in-namespace traffic allowed, internet egress only for pods labelled `app: tools` (private ranges excluded). The test plan has 7 checks in k8s/README.md. The gateway autoscaler runs between 2 and 5 replicas at 70 percent CPU. Test results (run on the Calico cluster, full output in `docs/evidence/networkpolicy-test.txt`): all 7 checks behave as expected. A pod without the `tools` label and a pod labelled `scouts` time out when they fetch https://example.com; a pod labelled `app=tools` receives the page; the same pod times out on a private address (192.168.0.1); the gateway reaches the profile service (HTTP 200); a pod in the `default` namespace cannot reach `profile.idea-validator` (timeout) but does reach the gateway `/health` (200). The scorer has one extra egress rule, to the model relay at 172.18.0.4:11500, and nothing else outside the namespace.

Safety behaviour tested with recorded Tool Layer responses (services/scouts/tests/test_behaviour.py): a poisoned page is stored only as neutralised data, an empty source is not a failure, an upstream timeout is retried and isolated to its query. Critic (M12) tests cover unsupported claims, injection samples, Unicode tricks and budget edges. Profile tests run on SQLite and on real Postgres (43 tests including the migration).

## 8. Known limits and next steps

- Retrieval labels are drafts until a person has checked them. The hybrid result may change.
- The analyst and ideation are rule based (no language model text). Ideas are built from gap descriptions, not novel products.
- Most cards are older than a year, so trend labels say `insufficient_data` for 25 of 40 niches.
- The gateway signs run ids but has no user concept inside the orchestrator and no cancel endpoint.
- Postgres and Redis run as single pods without backups. This is a local demo cluster.
- The scorer is a 1.5B model: it can follow the output format but its scores are noisy. Draft training labels came from llama3.1:8b and only about 70 rows were checked by hand, so held out numbers are indicative, not conclusive. The test split holds whole topics (about 15 ideas), which is small.
- The hosted fallback depends on the Gemini free tier (quota, model names change) and is reachable only through M5.
- Known limits left unfixed: the learning feature matches substrings (`go` matches `google`), and the demand rubric names features the code does not compute. Fixing either needs relabelling.
- AgentOps keeps traces in SQLite on one volume with a single replica.
- The evaluation set (30 ideas) is small and its expected verdicts were drafted by an assistant before the human check.

## 9. Appendices (not counted in the page limit)

- Screenshots (files in docs/screenshots, full checklist in docs/screenshots/README.md):
  1. Branch protection on main: pull requests only, one approving review, required check all-checks, no force push.
  2. PR #19 with every required check green.
  3. PR #10: the deliberate conflict on docs/ai-usage-log.md, its markers and the resolved merge that keeps both rows (03a to 03c).
  4. Green GitHub Actions run #23 for PR #19 (all-checks passed in 1 m 51 s).
  5. Failing GitHub Actions run #19 for PR #18: lint (ruff) failed, so the merge stayed blocked until the fix.
  6. Green Jenkins build #3: c2d636d deployed, Finished: SUCCESS.
  7. Failing Jenkins build #2: Deploy failed (no kustomization yet) and the post step rolled the deployments back.
  8. Every pod Running and Ready on images tagged c2d636d.
  9. Rollout status of all 14 deployments in Jenkins build #3.
  10. Rollback: a missing image tag on verdict, ImagePullBackOff, rollout undo restores c2d636d.
  11. NetworkPolicy test: 7 checks, all as expected.
  12. Profile page saved as version 2.
  13. Discover: agent steps and the ideas with their verdicts.
  14. Verdict card: PIVOT 55.0, confidence 88 percent, gates, six scores with confidence and evidence ids.
  15. Challenge: an objection backed by its cited evidence is accepted (1 accepted, 0 discarded) and the score drops from 55.0 to 53.5.
  16. What-if: raising Feasibility from 1 to 4 gives 70.0 and GO (16a); the edited idea is saved as a new version with its own what-if (16b).
  17. INSUFFICIENT EVIDENCE: the feasibility scorer abstained and the card says what is missing.
  18. Trace and replay of run-7475e06e8a (12 steps).
  19. AgenticOps dashboard: 86 runs, 975 steps, $0 spend.
  20. Drift report (PSI): five dimensions major, learning moderate.
  21. Retrieval evaluation with the real models on the in-memory store: vector recall at 5 0.333, hybrid 0.321, hybrid plus rerank 0.261 (see section 4).
  22. Fine-tuning comparison: fine-tuned MAE 0.472, base 1.044, hosted 1.354.
- AI-usage log: docs/ai-usage-log.md. Decision records: docs/decisions/. Contribution table: docs/contribution-table.md.
