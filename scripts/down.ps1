<#
.SYNOPSIS
  Stop the system started by scripts/up.ps1. Safe to run again. Keeps your data by default.

.DESCRIPTION
  Default: stop the port-forwards and scale every deployment to zero. The database volume, the
  secret and the cluster stay, so scripts/up.ps1 brings everything back (run it again, it scales
  nothing up by itself, the apply step restores the replica counts).

  -Delete:  also delete everything in k8s/base, including the namespace, the secret and the
            Postgres volume (all stored cards, users and runs are lost).
  -Cluster: additionally delete the kind cluster `idea`. Implies -Delete.

  STATUS: written but not tested yet.
#>
[CmdletBinding()]
param(
    [switch]$Delete,
    [switch]$Cluster
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$ClusterName = 'idea'
$Namespace = 'idea-validator'
$PidFile = Join-Path $env:TEMP 'idea-portforward.pids'
$ModelPidFile = Join-Path $env:TEMP 'idea-modelhost.pid'
if ($Cluster) { $Delete = $true }

function Write-Step([string]$Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }

Write-Step 'Stopping port-forwards'
if (Test-Path $PidFile) {
    foreach ($id in Get-Content $PidFile) { Stop-Process -Id ([int]$id) -Force -ErrorAction SilentlyContinue }
    Remove-Item $PidFile -Force
    Write-Host 'Stopped.'
} else {
    Write-Host 'No port-forwards recorded.'
}

# The model host is stopped only when scripts/up.ps1 started it (its process id was recorded).
if (Test-Path $ModelPidFile) {
    Stop-Process -Id ([int](Get-Content $ModelPidFile)) -Force -ErrorAction SilentlyContinue
    Remove-Item $ModelPidFile -Force
    Write-Host 'Stopped the model host.'
}

$clusters = @(kind get clusters 2>$null)
if ($clusters -notcontains $ClusterName) {
    Write-Host "Cluster '$ClusterName' does not exist. Nothing else to do."
    return
}

kubectl config use-context "kind-$ClusterName" | Out-Null

if ($Cluster) {
    Write-Step "Deleting the kind cluster '$ClusterName'"
    kind delete cluster --name $ClusterName
    docker rm -f model-relay *> $null
    return
}

if ($Delete) {
    Write-Step 'Deleting everything in k8s/base (data is lost)'
    kubectl delete -k k8s/base --ignore-not-found
    kubectl delete namespace $Namespace --ignore-not-found
    Write-Host "Done. The cluster '$ClusterName' is still there. Start again with scripts/up.ps1."
    return
}

Write-Step 'Scaling all workloads to zero (data and secret stay)'
kubectl -n $Namespace scale deployment --all --replicas=0
kubectl -n $Namespace scale statefulset --all --replicas=0
Write-Host 'Done. Bring it back with scripts/up.ps1.'
