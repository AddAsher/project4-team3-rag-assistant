<#
.SYNOPSIS
    Runs P4 on Docker Desktop's Kubernetes (Docker Desktop, Settings, Kubernetes, Enable).

.DESCRIPTION
    up       builds the image, creates the namespace and the Secret, installs or upgrades the chart and waits
    status   shows what runs
    forward  makes the API available on http://localhost:8000 until you press Ctrl+C
    down     uninstalls. The database and the uploaded files stay, unless you add -DeleteData

    It only ever uses the docker-desktop cluster, whichever one kubectl is set to.

.EXAMPLE
    .\scripts\k8s.ps1 up
    .\scripts\k8s.ps1 down -DeleteData
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('up', 'status', 'forward', 'down')]
    [string] $Command,
    # For down: also delete the database, the uploaded files, the password and the namespace.
    [switch] $DeleteData,
    # For forward: the port on your machine. 8000 is taken while P4 runs in Compose.
    [int] $Port = 8000
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$context = 'docker-desktop'
$namespace = 'p4-rag'
$release = 'rag-assistant'
$root = Split-Path -Parent $PSScriptRoot
$chart = Join-Path $root 'deploy/helm/rag-assistant'

function Invoke-Kubectl { & kubectl --context $context --namespace $namespace @args }
function Invoke-Helm { & helm --kube-context $context --namespace $namespace @args }
function Assert-Success([string] $Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed. See the messages above." }
}

function New-DatabaseSecret {
    # Made once and then kept, because Postgres keeps the password of its first start.
    $bytes = New-Object byte[] 24
    $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $random.GetBytes($bytes)
    $random.Dispose()
    $password = [BitConverter]::ToString($bytes).Replace('-', '').ToLower()
    $secret = @{
        apiVersion = 'v1'
        kind       = 'Secret'
        metadata   = @{ name = $release; namespace = $namespace }
        stringData = @{
            POSTGRES_PASSWORD = $password
            DATABASE_URL      = "postgresql+psycopg://p4app:$password@$release-db:5432/p4rag"
        }
    }
    # Through standard input, so the password is not visible in the list of processes.
    $secret | ConvertTo-Json -Depth 5 | & kubectl --context $context create --filename -
    Assert-Success 'Creating the Secret'
}

function Start-P4 {
    & docker build --quiet --tag "p4-rag-api:local" $root | Out-Null
    Assert-Success 'Building the image'
    # A tag per build, so that Kubernetes notices a new image.
    $id = (& docker image inspect 'p4-rag-api:local' --format '{{.Id}}').Replace('sha256:', '').Substring(0, 12)
    $tag = "k8s-$id"
    & docker tag 'p4-rag-api:local' "p4-rag-api:$tag"
    Assert-Success 'Tagging the image'

    if (-not (& kubectl --context $context get namespace $namespace --ignore-not-found --output name)) {
        & kubectl --context $context create namespace $namespace
        Assert-Success 'Creating the namespace'
    }
    if (-not (Invoke-Kubectl get secret $release --ignore-not-found --output name)) { New-DatabaseSecret }

    Invoke-Helm upgrade $release $chart --install --values (Join-Path $chart 'values-local.yaml') --set-string "image.tag=$tag" --wait --timeout 5m
    if ($LASTEXITCODE -ne 0) {
        Invoke-Kubectl get pods
        Write-Host "`nIf a pod shows ErrImagePull or ImagePullBackOff, the cluster can't see images built on this machine." -ForegroundColor Yellow
        Write-Host 'Turn on Docker Desktop, Settings, General, "Use containerd for pulling and storing images", then run this again.' -ForegroundColor Yellow
        Write-Host "For any other problem: kubectl --context $context --namespace $namespace describe pods" -ForegroundColor Yellow
        throw 'The installation failed.'
    }
    Invoke-Kubectl get pods
    Write-Host "`nReady. Next: .\scripts\k8s.ps1 forward" -ForegroundColor Green
}

function Stop-P4 {
    Invoke-Helm uninstall $release --ignore-not-found --wait --timeout 3m
    Assert-Success 'Uninstalling'
    if ($DeleteData) {
        # Everything in this namespace was made by this script.
        & kubectl --context $context delete namespace $namespace --ignore-not-found
        Assert-Success 'Deleting the namespace'
        # The images that "up" made, one per build.
        & docker image ls 'p4-rag-api:k8s-*' --format '{{.Repository}}:{{.Tag}}' | ForEach-Object { & docker image rm $_ | Out-Null }
        Write-Host 'Deleted, including the database and the uploaded files.'
    } else {
        Invoke-Kubectl get persistentvolumeclaims
        Write-Host 'Stopped. The data above is kept for the next "up". To delete it too: .\scripts\k8s.ps1 down -DeleteData'
    }
}

& kubectl --context $context get --raw /readyz | Out-Null
if ($LASTEXITCODE -ne 0) { throw "The docker-desktop cluster doesn't answer. Turn on Kubernetes in Docker Desktop's settings and wait until it runs." }

switch ($Command) {
    'up' { Start-P4 }
    'status' {
        Invoke-Helm list
        Invoke-Kubectl get 'pods,services,jobs,persistentvolumeclaims,networkpolicies'
    }
    'forward' {
        Write-Host "http://localhost:$Port/docs (Ctrl+C stops it)"
        Invoke-Kubectl port-forward "service/$release" "${Port}:8000"
    }
    'down' { Stop-P4 }
}
