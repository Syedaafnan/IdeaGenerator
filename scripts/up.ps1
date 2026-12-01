<#
.SYNOPSIS
  One command start for the whole system on a local kind cluster. Safe to run again.

.DESCRIPTION
  Steps: check Docker, create the kind cluster `idea` if missing, install Calico 3.28.2,
  build and load all service images, create the namespace and the secret `idea-secrets`
  from .env (random values for anything missing), apply k8s/base, wait for the rollouts,
  run the profile migration, load the card snapshot into the knowledge base, and open
  port-forwards to the gateway and the UI.

  Secrets are never printed. The secret is created only if it does not exist yet, so the
  Postgres password (fixed at first start of the database volume) is never rotated by a rerun.

  STATUS: written but not tested yet. Run it once with -SkipBuild -SkipLoad on a quiet machine first.

.PARAMETER SkipBuild   Do not build images (use the ones already in Docker).
.PARAMETER SkipLoad    Do not load the card snapshot into the knowledge base.
.PARAMETER NoPortForward  Do not start port-forwards.
.PARAMETER NoModelHost    Do not start the scoring model on the host GPU (serve.py). Use it when it already runs
                          or when you score with the hosted fallback only.
.PARAMETER TimeoutSeconds Per rollout wait, default 300.
#>
[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [switch]$SkipLoad,
    [switch]$NoPortForward,
    [switch]$NoModelHost,
    [int]$TimeoutSeconds = 300
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Cluster = 'idea'
$Context = "kind-$Cluster"
$Namespace = 'idea-validator'
$CalicoVersion = 'v3.28.2'
$CalicoUrl = "https://raw.githubusercontent.com/projectcalico/calico/$CalicoVersion/manifests/calico.yaml"
$PidFile = Join-Path $env:TEMP 'idea-portforward.pids'
$ModelPidFile = Join-Path $env:TEMP 'idea-modelhost.pid'
$ModelPort = 11500
$env:MSYS_NO_PATHCONV = '1'  # git bash would otherwise rewrite paths given to kubectl exec

function Write-Step([string]$Text) { Write-Host "`n== $Text" -ForegroundColor Cyan }
function Write-Warn([string]$Text) { Write-Host "WARNING: $Text" -ForegroundColor Yellow }

function Assert-Tool([string]$Name) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "$Name was not found on PATH. Install it first (see README.md, Requirements)."
    }
}

function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    # Run a native command, stop the script when it fails. Output goes to the console.
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe $($Arguments -join ' ') failed with exit code $LASTEXITCODE" }
}

function New-RandomSecret([int]$Bytes = 32) {
    $buffer = New-Object byte[] $Bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($buffer)
    # URL safe letters and digits only, so the value can sit inside DATABASE_URL.
    return ([Convert]::ToBase64String($buffer) -replace '[^A-Za-z0-9]', '').Substring(0, [Math]::Min(40, $Bytes))
}

function Test-ModelHost {
    try {
        $null = Invoke-WebRequest -Uri "http://127.0.0.1:$ModelPort/v1/models" -UseBasicParsing -TimeoutSec 3
        return $true
    } catch { return $false }
}

function Wait-Port([int]$Port, [int]$Seconds = 30) {
    for ($i = 0; $i -lt $Seconds; $i++) {
        try {
            $client = New-Object System.Net.Sockets.TcpClient
            $client.Connect('127.0.0.1', $Port)
            $client.Close()
            return $true
        } catch { Start-Sleep -Seconds 1 }
    }
    return $false
}

function Read-DotEnv([string]$Path) {
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $Path) {
        if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
        $name, $value = $line -split '=', 2
        $values[$name.Trim()] = $value.Trim().Trim('"').Trim("'")
    }
    return $values
}

# 1. Tools and Docker
Write-Step 'Checking tools and Docker'
foreach ($tool in 'docker', 'kind', 'kubectl') { Assert-Tool $tool }
docker info *> $null
if ($LASTEXITCODE -ne 0) { throw 'Docker is not running. Start Docker Desktop and run this script again.' }
Write-Host 'Docker is running.'

# 2. Cluster and Calico
Write-Step "Cluster '$Cluster'"
$existing = @(kind get clusters 2>$null)
if ($existing -contains $Cluster) {
    Write-Host "Cluster '$Cluster' already exists."
} else {
    Invoke-Native 'kind' @('create', 'cluster', '--config', 'k8s/kind-config.yaml')
}
Invoke-Native 'kubectl' @('config', 'use-context', $Context)

$calicoNode = kubectl -n kube-system get daemonset calico-node -o name 2>$null
if (-not $calicoNode) {
    Write-Step "Installing Calico $CalicoVersion (NetworkPolicy needs it)"
    Invoke-Native 'kubectl' @('apply', '-f', $CalicoUrl)
}
Invoke-Native 'kubectl' @('-n', 'kube-system', 'rollout', 'status', 'daemonset/calico-node', "--timeout=${TimeoutSeconds}s")
Invoke-Native 'kubectl' @('wait', '--for=condition=Ready', 'nodes', '--all', "--timeout=${TimeoutSeconds}s")

# 2b. CoreDNS. After a Docker restart its pods can sit in CreateContainerError and nothing resolves.
Write-Step 'Checking CoreDNS'
$dnsWanted = kubectl -n kube-system get deployment coredns -o jsonpath='{.spec.replicas}' 2>$null
$dnsReady = kubectl -n kube-system get deployment coredns -o jsonpath='{.status.readyReplicas}' 2>$null
if ([string]::IsNullOrEmpty($dnsReady) -or $dnsReady -ne $dnsWanted) {
    Write-Warn 'CoreDNS is not fully ready (usual after a Docker restart). Restarting its pods.'
    Invoke-Native 'kubectl' @('-n', 'kube-system', 'delete', 'pod', '-l', 'k8s-app=kube-dns')
    Invoke-Native 'kubectl' @('-n', 'kube-system', 'rollout', 'status', 'deployment/coredns', "--timeout=${TimeoutSeconds}s")
} else {
    Write-Host 'CoreDNS is ready.'
}

# 3. Images
$services = @(Get-ChildItem -Path (Join-Path $Root 'services') -Directory |
    Where-Object { Test-Path (Join-Path $_.FullName 'Dockerfile') } | ForEach-Object { $_.Name })
Write-Step "Images ($($services.Count) services)"
if ($SkipBuild) {
    Write-Host 'Skipping the build (-SkipBuild). Loading the images that exist.'
}
foreach ($name in $services) {
    $image = "idea/${name}:dev"
    if (-not $SkipBuild) {
        Write-Host "Building $image"
        Invoke-Native 'docker' @('build', '-q', '-f', "services/$name/Dockerfile", '-t', $image, '.')
    }
    docker image inspect $image *> $null
    if ($LASTEXITCODE -ne 0) { throw "Image $image does not exist. Run without -SkipBuild." }
    Invoke-Native 'kind' @('load', 'docker-image', $image, '--name', $Cluster)
}

# 4. Namespace and secret
Write-Step 'Namespace and secret'
Invoke-Native 'kubectl' @('apply', '-f', 'k8s/base/namespace.yaml')

$secretExists = kubectl -n $Namespace get secret idea-secrets -o name 2>$null
if ($secretExists) {
    Write-Host 'Secret idea-secrets already exists. Leaving it as it is (delete it by hand to change it).'
} else {
    $envPath = Join-Path $Root '.env'
    if (-not (Test-Path $envPath)) { Copy-Item (Join-Path $Root '.env.example') $envPath }
    $env_ = Read-DotEnv $envPath

    $generated = @()
    $placeholders = @('', 'change-me', 'changeme')
    foreach ($key in 'POSTGRES_PASSWORD', 'JWT_SECRET', 'RUN_ID_SECRET') {
        if (-not $env_.ContainsKey($key) -or $placeholders -contains $env_[$key]) {
            $env_[$key] = New-RandomSecret 40
            $generated += $key
        }
    }
    if ($generated.Count -gt 0) {
        # Keep the generated values in .env (gitignored) so a later run builds the same secret.
        $lines = @(Get-Content -LiteralPath $envPath | Where-Object {
            $n = ($_ -split '=', 2)[0].Trim(); $generated -notcontains $n })
        foreach ($key in $generated) { $lines += "$key=$($env_[$key])" }
        [System.IO.File]::WriteAllLines($envPath, [string[]]$lines, (New-Object System.Text.UTF8Encoding($false)))
        Write-Host "Generated and saved to .env: $($generated -join ', ') (values not shown)."
    }

    $secretValues = [ordered]@{
        POSTGRES_PASSWORD = $env_['POSTGRES_PASSWORD']
        DATABASE_URL      = "postgresql://idea:$($env_['POSTGRES_PASSWORD'])@postgres:5432/ideagen"
        JWT_SECRET        = $env_['JWT_SECRET']
        RUN_ID_SECRET     = $env_['RUN_ID_SECRET']
    }
    foreach ($optional in 'GEMINI_API_KEY', 'KEY1', 'KEY2', 'KEY3', 'GITHUB_TOKEN', 'PRODUCTHUNT_TOKEN', 'REDDIT_TOKEN') {
        if ($env_.ContainsKey($optional) -and $env_[$optional]) { $secretValues[$optional] = $env_[$optional] }
    }

    # An env file keeps the values off the command line. It is deleted right after use.
    $tmp = New-TemporaryFile
    try {
        Set-Content -LiteralPath $tmp -Value ($secretValues.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }) -Encoding ascii
        Invoke-Native 'kubectl' @('-n', $Namespace, 'create', 'secret', 'generic', 'idea-secrets', "--from-env-file=$tmp")
    } finally {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
}

# 4b. Scoring model. It runs on the host GPU (the kind nodes have no GPU), served by
# jobs/finetune/serve.py on port 11500. The scorer reaches it through a relay container on the kind
# network, because the host address lies inside the Calico pod range (see k8s/base/services/scorer-model.yaml).
Write-Step 'Scoring model (host process and relay)'
if ($NoModelHost) {
    Write-Host 'Skipping the model host (-NoModelHost).'
} elseif (Test-ModelHost) {
    Write-Host "The model host already answers on port $ModelPort."
} else {
    $trainPython = Join-Path $Root 'jobs/finetune/.venv-train/Scripts/python.exe'
    if (-not (Test-Path $trainPython)) {
        Write-Warn "No training environment at $trainPython. Start the model by hand: cd jobs/finetune; .venv-train/Scripts/python.exe -u serve.py --port $ModelPort"
    } else {
        $work = Join-Path $Root 'jobs/finetune'
        $proc = Start-Process $trainPython -ArgumentList @('-u', 'serve.py', '--port', "$ModelPort") `
            -WorkingDirectory $work -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $work 'serve_run.log') -RedirectStandardError (Join-Path $work 'serve_run.err.log')
        $proc.Id | Set-Content $ModelPidFile
        Write-Host 'Loading the model on the GPU (up to about 3 minutes)...'
        for ($i = 0; $i -lt 90 -and -not (Test-ModelHost); $i++) { Start-Sleep -Seconds 2 }
        if (Test-ModelHost) { Write-Host 'The model host is up.' } else { Write-Warn 'The model host did not answer. See jobs/finetune/serve_run.err.log. The scorer and the validators stay not ready until it does.' }
    }
}

$relayRunning = docker inspect model-relay --format '{{.State.Running}}' 2>$null
if ($relayRunning -ne 'true') {
    docker rm -f model-relay *> $null
    Invoke-Native 'docker' @('run', '-d', '--restart', 'unless-stopped', '--name', 'model-relay', '--network', 'kind', 'alpine/socat', "tcp-listen:$ModelPort,fork,reuseaddr", "tcp:host.docker.internal:$ModelPort")
}
$networks = docker inspect model-relay --format '{{json .NetworkSettings.Networks}}' | ConvertFrom-Json
$relayIp = $networks.kind.IPAddress
if ($relayIp -and -not ((Get-Content (Join-Path $Root 'k8s/base/services/scorer-model.yaml') -Raw) -match [regex]::Escape($relayIp))) {
    Write-Warn "The relay has address $relayIp, which is not in k8s/base/services/scorer-model.yaml. Put it in the Endpoints and the NetworkPolicy there, then apply again."
} else {
    Write-Host "The relay model-relay is running at $relayIp."
}

# 5. Apply and wait
Write-Step 'Applying k8s/base'
Invoke-Native 'kubectl' @('apply', '-k', 'k8s/base')

Write-Step 'Metrics server (kubectl top and the gateway autoscaler)'
Invoke-Native 'kubectl' @('apply', '-f', 'k8s/addons/metrics-server.yaml')

# The gateway Deployment leaves replicas to the autoscaler, and an autoscaler is switched off at 0 replicas.
# After scripts/down.ps1 the gateway would stay at 0, so give it its minimum back.
$gatewayReplicas = kubectl -n $Namespace get deployment gateway -o jsonpath='{.spec.replicas}'
if ($gatewayReplicas -eq '0') { Invoke-Native 'kubectl' @('-n', $Namespace, 'scale', 'deployment/gateway', '--replicas=2') }

Write-Step 'Waiting for Postgres and Redis first'
Invoke-Native 'kubectl' @('-n', $Namespace, 'rollout', 'status', 'statefulset/postgres', "--timeout=${TimeoutSeconds}s")
Invoke-Native 'kubectl' @('-n', $Namespace, 'rollout', 'status', 'deployment/redis', "--timeout=${TimeoutSeconds}s")

Write-Step 'Waiting for all deployments'
$failed = @()
foreach ($deployment in @(kubectl -n $Namespace get deployments -o name)) {
    kubectl -n $Namespace rollout status $deployment "--timeout=${TimeoutSeconds}s"
    if ($LASTEXITCODE -ne 0) { $failed += $deployment }
}
if ($failed.Count -gt 0) {
    Write-Warn "Not ready: $($failed -join ', '). Check with: kubectl -n $Namespace get pods; kubectl -n $Namespace describe $($failed[0])"
    Write-Warn 'The scorer needs a model server or hosted keys (decision record 0003). The rest can still be used.'
}

# 6. Profile migration
Write-Step 'Profile database migration'
# The profile pod already ran this in its init container. Running it again is harmless and proves the schema.
kubectl -n $Namespace exec deploy/profile -c profile -- alembic upgrade head
if ($LASTEXITCODE -ne 0) { Write-Warn 'Could not run the migration by hand. Check: kubectl -n idea-validator logs deploy/profile -c migrate' }

# 7. Card snapshot
# The load runs from the HOST. Inside the kb pod it is killed for lack of memory (exit 137): embedding
# 5000 cards needs more than the pod limit. It writes straight to Postgres through a port-forward.
if (-not $SkipLoad) {
    Write-Step 'Knowledge base cards'
    $snapshot = Join-Path $Root 'jobs/ingestion/snapshots/cards.jsonl'
    $count = kubectl -n $Namespace exec statefulset/postgres -- psql -U idea -d ideagen -tAc 'select count(*) from kb_cards' 2>$null
    if ($LASTEXITCODE -eq 0 -and ($count -join '').Trim() -match '^\d+$' -and [int]($count -join '').Trim() -gt 0) {
        Write-Host "The knowledge base already holds $(($count -join '').Trim()) cards. Skipping the load."
    } elseif (-not (Test-Path $snapshot)) {
        Write-Warn "No snapshot at $snapshot. Run the scouts CronJob or copy cards.jsonl there."
    } else {
        $python = Join-Path $Root '.venv/Scripts/python.exe'
        if (-not (Test-Path $python)) {
            Write-Warn 'No repo virtual environment (.venv). Create it and install services/kb/requirements.txt, then load by hand (README.md, step 6).'
        } else {
            $b64 = kubectl -n $Namespace get secret idea-secrets -o jsonpath='{.data.DATABASE_URL}'
            $url = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64))
            $local = $url -replace '@postgres:5432/', '@127.0.0.1:55433/'
            $pf = Start-Process kubectl -ArgumentList @('-n', $Namespace, 'port-forward', 'svc/postgres', '55433:5432') -WindowStyle Hidden -PassThru
            try {
                if (-not (Wait-Port 55433 30)) { throw 'The Postgres port-forward did not open.' }
                Write-Host 'Loading and embedding the cards (about 6 minutes)...'
                $env:DATABASE_URL = $local  # only for this process, never printed
                Push-Location (Join-Path $Root 'services/kb')
                try { & $python -m kb_service.load $snapshot } finally { Pop-Location }
                if ($LASTEXITCODE -ne 0) { Write-Warn 'The card load failed. Run it by hand (README.md, step 6).' }
            } finally {
                Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
                Stop-Process -Id $pf.Id -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

# 8. Port-forwards
if (-not $NoPortForward) {
    Write-Step 'Port-forwards'
    if (Test-Path $PidFile) {
        foreach ($old in Get-Content $PidFile) { Stop-Process -Id ([int]$old) -Force -ErrorAction SilentlyContinue }
        Remove-Item $PidFile -Force
    }
    $gateway = Start-Process kubectl -ArgumentList @('-n', $Namespace, 'port-forward', 'svc/gateway', '18080:80') -WindowStyle Hidden -PassThru
    $ui = Start-Process kubectl -ArgumentList @('-n', $Namespace, 'port-forward', 'svc/ui', '8080:8080') -WindowStyle Hidden -PassThru
    @($gateway.Id, $ui.Id) | Set-Content $PidFile
    Write-Host ''
    Write-Host 'Gateway: http://localhost:18080   (health: http://localhost:18080/health)' -ForegroundColor Green
    Write-Host 'UI:      http://localhost:8080' -ForegroundColor Green
    Write-Host 'Stop everything with scripts/down.ps1'
} else {
    Write-Host 'Done. Port-forward by hand: kubectl -n idea-validator port-forward svc/ui 8080:8080'
}
