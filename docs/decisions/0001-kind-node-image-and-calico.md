# Decision 0001: kind node image pinned to Kubernetes 1.31.4, Calico 3.28.2

Date: 2026-11-28

## Context

The local cluster runs on kind inside Docker Desktop with WSL2. The WSL2 kernel on the demo laptop uses cgroup v1. The default node image of kind 0.33 ships a Kubernetes version whose kubelet refuses to start on cgroup v1, so `kind create cluster` failed with "kubelet is configured to not run on a host using cgroup v1".

## Decision

Pin the node image to `kindest/node:v1.31.4` in `k8s/kind-config.yaml`. Disable the default CNI and install Calico 3.28.2 so that NetworkPolicy is enforced.

## Alternatives

- Switch WSL2 to cgroup v2 with a kernel command line setting. Rejected for now: it restarts WSL and stops every running container on the laptop.

## Consequences

The cluster does not follow the newest Kubernetes version. This is acceptable for the project. Revisit if WSL is moved to cgroup v2.
