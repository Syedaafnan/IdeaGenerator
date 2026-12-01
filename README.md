# Idea Generator with Go / No-Go

A multi-agent system on Kubernetes. Discover mode proposes ideas that fit a student profile. Validate mode returns GO, PIVOT, NO-GO or INSUFFICIENT EVIDENCE. The verdict comes from plain code (the verdict engine, M11), never from a language model. Models only give evidence-backed scores.

Status: work in progress. Commands below were written from the manifests and scripts and have not all been run end to end yet. Lines marked UNTESTED need a first run.

## Layout

- `libs/schemas`: shared JSON contracts (Pydantic)
- `services/`: one folder per module, one Dockerfile each (build context is the repository root)
- `jobs/`: ingestion, fine-tuning, evaluation
- `rubrics/`, `config/`, `eval/`: versioned rubrics, thresholds, labelled sets
- `k8s/`: Kubernetes manifests (Kustomize base), kind config
- `docs/`: report material, decision records, AI-usage log, screenshots, contribution table

## Requirements

Windows, macOS or Linux with Docker (about 16 GB for Docker), `kind` 0.33 or newer, `kubectl`, Python 3.12 or 3.13 for local tests, Node 22 or newer for the UI tests. An NVIDIA GPU is needed only to fine-tune the scoring model (`jobs/finetune`), not to run the system.

## Configuration

Copy `.env.example` to `.env` and fill in the values. Never commit `.env`.

| Name | Needed | Meaning |
|---|---|---|
| `POSTGRES_PASSWORD` | yes | Password of the `idea` database user |
| `DATABASE_URL` | yes | `postgresql://idea:<POSTGRES_PASSWORD>@postgres:5432/ideagen` (one URL for every service) |
| `JWT_SECRET` | yes | At least 32 random characters, signs login tokens |
| `RUN_ID_SECRET` | yes | Random string that signs run ids, shared by all gateway replicas |
| `GEMINI_API_KEY` or `KEY1` to `KEY3` | optional | Hosted fallback scorer. The system runs without them |
| `GITHUB_TOKEN`, `PRODUCTHUNT_TOKEN`, `REDDIT_TOKEN` | optional | Raise rate limits or enable the extra sources. Skipped when missing |

## Start everything on kind

The manual steps below were run by hand on 2026-11-29 and produced a first real verdict through the whole system (gateway, orchestrator, validators, knowledge base, scorer, fine-tuned model). The one-command script `scripts/up.ps1` does the same steps but has NOT been run yet: try it first with `-SkipBuild -SkipLoad` on a machine with free memory.

```
powershell -ExecutionPolicy Bypass -File scripts/up.ps1
```

It checks Docker, creates the cluster and Calico if missing, restarts CoreDNS if needed, builds and loads the images, starts the scoring model on the host GPU and its relay container, makes random secrets for anything missing in `.env`, applies the manifests, installs metrics-server, loads the cards from the host, and opens port-forwards (gateway on 18080, UI on 8080). Options: `-SkipBuild`, `-SkipLoad`, `-NoPortForward`, `-NoModelHost`. Stop with `scripts/down.ps1` (keeps data and stops the model host it started), `scripts/down.ps1 -Delete` (deletes the namespace and data) or `scripts/down.ps1 -Cluster` (also deletes the cluster and the relay).

### The manual steps

Run from the repository root. On Windows with git bash, set `MSYS_NO_PATHCONV=1` before `kubectl exec` commands with paths, or bash rewrites the paths.

```sh
# 1. Cluster with Calico (NetworkPolicy is enforced). Skip if `kind get clusters` lists `idea`.
kind create cluster --name idea --config k8s/kind-config.yaml
#    then install Calico 3.28.2 as described in docs/decisions/0001-kind-node-image-and-calico.md

# 1b. After EVERY Docker restart the CoreDNS pods can be stuck in CreateContainerError: restart them
kubectl -n kube-system delete pod -l k8s-app=kube-dns

# 2. Build every image (tag dev) and load it into kind
for d in services/*/; do
  n=$(basename "$d")
  [ -f "$d/Dockerfile" ] && docker build -f "$d/Dockerfile" -t "idea/$n:dev" . && kind load docker-image "idea/$n:dev" --name idea
done

# 3. The scoring model runs on the HOST GPU (the kind nodes have no GPU). Start it and its relay.
cd jobs/finetune && .venv-train/Scripts/python.exe -u serve.py --port 11500      # needs models/scorer-merged, log serve_run.log
docker run -d --restart unless-stopped --name model-relay --network kind alpine/socat \
  tcp-listen:11500,fork,reuseaddr tcp:host.docker.internal:11500
docker inspect model-relay        # its address on the kind network must match k8s/base/services/scorer-model.yaml (172.18.0.4)
#    The relay is needed because the host address 192.168.65.254 lies inside the Calico pod range, so pod traffic never leaves the cluster.
#    The scorer and the validators stay not ready until the model host answers: curl http://127.0.0.1:11500/v1/models

# 4. Namespace, then the secret (never commit these values)
kubectl apply -f k8s/base/namespace.yaml
kubectl -n idea-validator create secret generic idea-secrets \
  --from-literal=POSTGRES_PASSWORD='<password>' \
  --from-literal=DATABASE_URL='postgresql://idea:<password>@postgres:5432/ideagen' \
  --from-literal=JWT_SECRET='<32 or more random characters>' \
  --from-literal=RUN_ID_SECRET='<random string>'
#    Optional: --from-literal=KEY1=... KEY2 KEY3 (hosted model keys, used only by the tool layer) and the source tokens

# 5. Everything else (Postgres with pgvector, Redis, all services, NetworkPolicies, CronJob), then metrics-server
kubectl apply -k k8s/base
kubectl apply -f k8s/addons/metrics-server.yaml          # needed for kubectl top and the gateway autoscaler

# 6. Wait for the pods (profile first runs its database migration in an init container)
kubectl -n idea-validator get pods -w
kubectl -n idea-validator rollout status deploy/gateway

# 7. Load the collected cards into the knowledge base from the HOST (5028 cards, about 6 minutes).
#    Do NOT load inside the kb pod: embedding the cards there is killed for lack of memory (exit 137).
kubectl -n idea-validator port-forward svc/postgres 55433:5432 &
cd services/kb
DATABASE_URL='postgresql://idea:<password>@127.0.0.1:55433/ideagen' \
  ../../.venv/Scripts/python.exe -m kb_service.load ../../jobs/ingestion/snapshots/cards.jsonl

# 8. Open the system. The gateway Service listens on port 80 (not 8000).
kubectl -n idea-validator port-forward svc/gateway 18080:80      # API, health at http://localhost:18080/health
kubectl -n idea-validator port-forward svc/ui 8080:8080          # browse to http://localhost:8080 and sign up
```

To check the network model, run the 7 tests in `k8s/README.md` (NetworkPolicy test plan, results in `docs/evidence/networkpolicy-test.txt`).

Notes:

- The fine-tuned model is a host process, not a container in the cluster: the laptop GPU has 8 GB and kind has no GPU. Say so in the report. If it is not running, the hosted fallback (through the tool layer, `POST /llm/chat`, keys KEY1 to KEY3) can answer, but a model host that is down keeps the scorer and validators not ready.
- The knowledge base serialises its searches (`KB_MAX_CONCURRENT_SEARCHES`, default 1) so that the model memory of several searches cannot kill the pod.
- Stop with `scripts/down.ps1`. Remove the cluster with `scripts/down.ps1 -Cluster` or `kind delete cluster --name idea` (then also `docker rm -f model-relay`).
- Delivery after merge is done by Jenkins (see `k8s/README.md`), not by hand.

## How to run the tests per service

Create one virtual environment at the repository root and install the shared schemas, then run each service from its own folder (the `verdict` and `tools` services both use a package called `app`, so tests must not be mixed in one run).

```sh
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e libs/schemas          # Linux or macOS: .venv/bin/python
.venv/Scripts/python.exe -m pip install -r services/<name>/requirements.txt   # once per service

cd services/<name> && ../../.venv/Scripts/python.exe -m pytest -q
```

| Service | Folder | Extra notes |
|---|---|---|
| Verdict engine | `services/verdict` | no extras |
| Profile and cache | `services/profile` | SQLite by default. Set `PROFILE_TEST_DATABASE_URL=postgresql+psycopg2://postgres:test@127.0.0.1:55432/profile_test` for real Postgres (`docker run -d -p 55432:5432 -e POSTGRES_PASSWORD=test pgvector/pgvector:pg16`, then create database `profile_test`) |
| Tool layer | `services/tools` | no network, everything uses recorded fixtures |
| Scouts | `services/scouts` | includes `tests/test_behaviour.py` (poisoned page, empty source, timeout) |
| Knowledge base | `services/kb` | Postgres tests run only with `KB_TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/postgres` |
| Critic | `services/critic` | no extras |
| Analyst | `services/analyst` | no extras |
| Ideation | `services/ideation` | no extras |
| Gateway | `services/gateway` | no extras |
| UI | `services/ui` | `npm ci && npm test` (Vitest), `npm run build` |
| Orchestrator, validators, scorer, agentops | `services/<name>` | no extras |
| Shared schemas | `libs/schemas` | `pytest` from that folder |
| Fine-tuning data pipeline | `jobs/finetune` | `pytest` from that folder |

Lint and types (the same commands CI runs): `ruff check .` from the repository root, and `mypy` per service folder.

Retrieval evaluation (needs the cards loaded in Postgres):

```sh
cd services/kb
DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/postgres PYTHONPATH=. \
  ../../.venv/Scripts/python.exe ../../eval/retrieval_eval.py eval
```

The labels in `eval/retrieval_labels.yaml` are keyword-rule drafts until a person has checked them (see `docs/report/report.md`).

## Project documents

- Report draft: `docs/report/report.md`
- Decision records: `docs/decisions/`
- AI-usage log: `docs/ai-usage-log.md`
- Contribution table: `docs/contribution-table.md`
- Screenshot checklist: `docs/screenshots/README.md`
