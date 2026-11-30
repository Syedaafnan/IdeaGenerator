# Jenkins (local delivery)

Jenkins runs in one container next to the kind cluster `idea`. It polls `main` every 2 minutes and runs the `Jenkinsfile`: build one image per service tagged with the short commit SHA, load the images into kind, apply `k8s/base` through an overlay, wait for every rollout and roll back with `kubectl rollout undo` if one fails.

## Setup

The cluster must be running first (`kind get clusters` shows `idea`).

```powershell
cd jenkins
mkdir secrets
# Internal address (idea-control-plane:6443), reachable because Jenkins joins the kind network.
kind get kubeconfig --internal --name idea | Out-File -Encoding ascii secrets/kubeconfig
"admin password of your choice" | Out-File -NoNewline -Encoding ascii secrets/jenkins_admin_password
"<github user with read access>" | Out-File -NoNewline -Encoding ascii secrets/github_user
"<token with repo read scope>"   | Out-File -NoNewline -Encoding ascii secrets/github_token
docker compose up -d --build
```

Open http://127.0.0.1:8090, log in as `admin`. The job `idea-generator-deliver` is created by configuration as code. Run it once by hand; after that, polling picks up every merge to `main`.

`jenkins/secrets/` is ignored by git. Never commit it.

## Resource use

The container is limited to 1.5 GB RAM and 2 CPUs and runs one build at a time. A full build rebuilds all service images, so expect several minutes and high CPU during the build stage.
