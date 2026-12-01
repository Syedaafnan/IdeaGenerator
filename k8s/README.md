# Kubernetes, CI and delivery

How the platform pieces fit together. Cluster: kind with Calico, name `idea`, context `kind-idea`, namespace `idea-validator` (see `kind-config.yaml` and `docs/decisions/0001-kind-node-image-and-calico.md`).

## Layout

| Path | What |
|---|---|
| `k8s/base/` | Kustomize base: namespace, shared ConfigMap, NetworkPolicies, gateway Deployment, Service and autoscaler |
| `k8s/base/services/` | One file per service (Deployment and Service), Postgres, Redis, the scouts CronJob (copy of `jobs/ingestion/cronjob.yaml`, keep in sync) |
| `k8s/base/examples/deployment-template.yaml` | Commented pattern for a new service. Validated in CI, not deployed |
| `.github/workflows/pr-checks.yml` | Checks on every pull request |
| `Jenkinsfile` | Delivery after merge: build, load into kind, apply, verify, roll back on failure |
| `docker-compose.yml` | Local Postgres (pgvector) and Redis for development only |

## How the pieces fit

1. A pull request runs `pr-checks`. Only when it is green and reviewed does it merge into protected `main`.
2. Jenkins polls the repository every 2 minutes (a webhook cannot reach a laptop). On a new commit it builds one image per `services/*/Dockerfile`, tagged `idea/<service>:<short SHA>`.
3. Images are loaded into kind (`kind load docker-image`), so no registry is needed.
4. Jenkins writes a small overlay that pins every built image to the commit tag, then runs `kubectl apply -k` on it. The overlay references `k8s/base`.
5. `kubectl rollout status` waits for every Deployment. If anything fails, the pipeline runs `kubectl rollout undo` on every Deployment.

## Adding a service

1. Create `services/<name>/` with a `Dockerfile` that listens on port 8000 and serves `/health` and `/ready`.
2. Copy `k8s/base/examples/deployment-template.yaml` to `k8s/base/<name>-deployment.yaml`, rename it, add a Service if others call it, and list the files in `k8s/base/kustomization.yaml`.
3. Add an entry under `images:` in `kustomization.yaml` (`name: idea/<name>`) so the tag can be replaced at deploy time.

The Deployment name must be unique. Jenkins builds every folder in `services/` that has a Dockerfile, and the image name must be `idea/<folder name>`.

## NetworkPolicy model

Files: `networkpolicy-default-deny.yaml` and `networkpolicy-allow.yaml`.

- Default deny: no ingress and no egress for any pod in the namespace.
- Allowed for all pods: traffic between pods in the namespace, and DNS to `kube-dns` in `kube-system`.
- Internet egress (ports 80 and 443, private ranges excluded) only for pods labelled `app: tools`. Only the tool layer (M5) may fetch external data.
- The gateway accepts ingress on port 8000 from outside the namespace.

Demo for the evidence pack (needs the `tools` and one other pod to exist, or use throwaway pods with the labels):

```sh
# Non-tools pod: must FAIL
kubectl -n idea-validator run np-test --rm -it --restart=Never --image=busybox:1.36 -- wget -T 5 -qO- https://example.com
# Pod labelled app=tools: must WORK
kubectl -n idea-validator run np-tools --rm -it --restart=Never --labels=app=tools --image=busybox:1.36 -- wget -T 5 -qO- https://example.com
```

### NetworkPolicy test plan

Run after `kubectl apply -k k8s/base` on the Calico cluster. Each row is one test with its expected result, to be pasted into the evidence pack.

| # | Test | Command (namespace `idea-validator`) | Expected |
|---|---|---|---|
| 1 | Non-tools pod cannot reach the internet | `kubectl run np1 --rm -it --restart=Never --image=busybox:1.36 -- wget -T 5 -qO- https://example.com` | times out |
| 2 | Pod labelled `app=tools` can reach the internet | same with `--labels=app=tools` | HTML returned |
| 3 | Private ranges are blocked even for tools | `--labels=app=tools`, `wget -T 5 -qO- http://192.168.0.1` | times out |
| 4 | Pods reach each other | `kubectl exec deploy/gateway -- python -c "import urllib.request;print(urllib.request.urlopen('http://profile:8000/health').status)"` | 200 |
| 5 | Scouts and other agents have no direct internet | `kubectl run np5 --rm -it --restart=Never --labels=app=scouts --image=busybox:1.36 -- wget -T 5 -qO- https://example.com` (the CronJob pods carry the same label) | times out |
| 6 | A pod in another namespace cannot reach a service | `kubectl -n default run np6 --rm -it --restart=Never --image=busybox:1.36 -- wget -T 5 -qO- http://profile.idea-validator:8000/health` | times out |
| 7 | Gateway and UI accept outside traffic | `kubectl -n default run np7 --rm -it --restart=Never --image=busybox:1.36 -- wget -T 5 -qO- http://gateway.idea-validator/health` | 200 |

Only M5 (`app: tools`) has an internet egress rule, so the scouts must call `http://tools:8000`. Calico must be running for rules to be enforced (a plain kind cluster ignores them).

## Autoscaler

`gateway-hpa.yaml` scales the gateway between 2 and 5 replicas at 70 percent CPU of the request. It needs metrics-server. kind does not ship it. Install it once and allow insecure kubelet TLS for kind:

```sh
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
kubectl -n kube-system patch deployment metrics-server --type=json -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
```

## Secrets

Never committed. Create them from your local `.env`:

```sh
kubectl -n idea-validator create secret generic idea-secrets --from-env-file=.env
```

The gateway Deployment reads `idea-secrets` as optional environment variables.

## Validate manifests without a cluster

```sh
kubectl kustomize k8s/base                       # build
kubectl apply --dry-run=client -k k8s/base       # client side dry run
```

CI runs the same build through `kubeconform` against Kubernetes 1.31.4 schemas.

## Rollout and rollback by hand

```sh
kubectl config use-context kind-idea
kubectl -n idea-validator get pods
kubectl -n idea-validator set image deploy/gateway gateway=idea/gateway:<new tag>   # or let Jenkins apply
kubectl -n idea-validator rollout status deploy/gateway
kubectl -n idea-validator rollout history deploy/gateway
kubectl -n idea-validator rollout undo deploy/gateway                              # back to the previous revision
kubectl -n idea-validator rollout undo deploy/gateway --to-revision=2              # a specific revision
```

The strategy is RollingUpdate with `maxUnavailable: 0`, so a bad image never takes the old pods away: the new pods fail their `/ready` probe and the old ones keep serving. To demonstrate rollback, deploy a tag that does not exist or a build whose `/ready` returns 503, wait for `rollout status` to time out, then run `rollout undo`. Jenkins does the same automatically in its `post { failure }` block.

## CI (GitHub Actions)

`pr-checks.yml` jobs: lint (ruff), type check (mypy, per folder), unit tests (pytest, per folder, skipped when a folder has no tests), retrieval quality gate (runs `eval/retrieval_gate.py` when it exists), docker build plus Trivy scan (one matrix job per `services/*` folder with a Dockerfile, tagged with the commit SHA, fails on CRITICAL with a fix available), and manifest validation (kubeconform).

Folders are found by `.github/scripts/discover.sh`, so new services are picked up with no workflow edit. Jobs whose list is empty are skipped, and a skipped job counts as passed.

Branch protection: require the single job **all-checks**. It fails if any other job failed or was cancelled, so the dynamic matrix job names do not have to be listed one by one.

## Jenkins setup

- Jenkins runs in a container with the Docker socket mounted, and with `git`, `docker`, `kind` and `kubectl` installed.
- Add a Secret file credential with id `kind-idea-kubeconfig`. Export it with `kind get kubeconfig --name idea` and make the server address reachable from the Jenkins container (for example `host.docker.internal` instead of `127.0.0.1`, and add that name to the API server certificate SANs in `kind-config.yaml` if TLS verification fails, or set `insecure-skip-tls-verify` for the local demo only).
- Create a Pipeline job from SCM pointing at the repository. `pollSCM` in the Jenkinsfile sets the 2 minute polling.
