# Contribution table

Template from the project guide, Section 11.2. Names, roll numbers, hours and signatures are placeholders that the group fills in at the end. The pull request rows must be filled from the real git history (`git log --author`, merged pull requests) and must match it. Do not fill them by estimate.

All code was written with AI under the members' direction (see `docs/ai-usage-log.md`). Both members must be able to explain every module listed below, not only their own.

| Area | Member 1 (name: TODO, roll no.: TODO) = Member A | Member 2 (name: TODO, roll no.: TODO) = Member B |
|---|---|---|
| Role | GPU, model and platform side | Product, data and services side |
| Modules owned | Scaffold and kind cluster (decision 0001), shared schemas, CI/CD and Kubernetes base (M14), AgenticOps (M13), scorer service and fine-tuning (M10), validation agents (M9), orchestrator (M3), rubrics, decision records 0002 and 0003, evaluation sets and tuning | Verdict engine (M11), profile and cache (M2), tool layer (M5), scouts and ingestion (M4), knowledge base (M6) and retrieval evaluation, critic (M12), niche analyst (M7), idea generator (M8), gateway and UI (M1), manifests for ideation, ui and scouts, behaviour tests |
| Pull requests authored | TODO (from git history) | TODO (from git history) |
| Pull requests reviewed | TODO (reviews of Member B's pull requests) | TODO (reviews of Member A's pull requests) |
| Approximate hours | TODO | TODO |
| Signature | | |

## Notes for the final check

- The two members share one laptop. Commits are made under the GitHub account of whoever is at the keyboard, and commit dates are never changed.
- Every pull request needs one review from the other member. The deliberate merge conflict pull request is listed under both members.
- Before signing, compare this table with `git shortlog -sn` and the pull request list, and change the table, not the history.
