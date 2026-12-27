<#
.SYNOPSIS
    Runs the security scans in Docker. CI (.github/workflows/security.yml) uses this same script.

.DESCRIPTION
    secrets       gitleaks over the whole Git history
    dependencies  pip-audit on both requirements files
    code          ruff's security rules on app, scripts and migrations
    image         builds the Docker image and scans it with Trivy
    config        Trivy on the Dockerfile, the Helm chart and Terraform

    HIGH and CRITICAL findings that have a fix make the scan fail. Everything else is only shown.
    pip-audit gives no severity, so there every finding with a fix fails. What to do then:
    docs/DEVELOPMENT.md, "When a security scan fails".

.EXAMPLE
    .\scripts\security-scan.ps1
    .\scripts\security-scan.ps1 -Scan image,config
#>
param(
    [ValidateSet('all', 'secrets', 'dependencies', 'code', 'image', 'config')]
    [string[]] $Scan = @('all'),
    # Scan the image in this folder (OCI layout) instead of building it. CI uses it to scan what it publishes.
    [string] $ImageFolder = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Gitleaks = 'ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f'
$Trivy = 'aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36'
$PipAudit = 'pip-audit==2.10.1'
$Image = 'p4-rag-api:scan'
$Gate = @('--severity', 'HIGH,CRITICAL', '--exit-code', '1')

$root = Split-Path -Parent $PSScriptRoot
$repo = @('--volume', "${root}:/repo:ro", '--workdir', '/repo')
# Trivy downloads its database once and keeps it here.
$cache = @('--volume', 'p4-trivy-cache:/root/.cache')

function Invoke-Docker([string[]] $Arguments) {
    & docker @Arguments | Out-Host
    return $LASTEXITCODE -eq 0
}

function Test-Secrets {
    # The container's user doesn't own the folder, and Git refuses that by default.
    $trust = @('--env', 'GIT_CONFIG_COUNT=1', '--env', 'GIT_CONFIG_KEY_0=safe.directory', '--env', 'GIT_CONFIG_VALUE_0=*')
    return Invoke-Docker (@('run', '--rm') + $trust + $repo + @($Gitleaks, 'git', '/repo', '--no-banner', '--redact', '--verbose'))
}

function Test-Dependencies {
    # The same base image as the app.
    $python = (Select-String -Path (Join-Path $root 'Dockerfile') -Pattern '^FROM (\S+)').Matches[0].Groups[1].Value
    $command = "pip install --quiet --root-user-action=ignore --disable-pip-version-check $PipAudit && " +
        'pip-audit --no-deps --disable-pip --progress-spinner off --format json -r requirements.txt -r requirements-dev.txt'
    $json = & docker (@('run', '--rm') + $repo + @($python, 'sh', '-c', $command))
    if (-not $json) { return $false }
    $packages = @((($json -join "`n") | ConvertFrom-Json).dependencies)
    $ok = $true
    foreach ($package in $packages) {
        # A package that pip-audit can't look up has a skip_reason instead of a version.
        if ($package.PSObject.Properties['skip_reason']) {
            Write-Host "$($package.name): not checked, $($package.skip_reason)"
            $ok = $false
            continue
        }
        foreach ($finding in @($package.vulns)) {
            $fixes = @($finding.fix_versions) -join ', '
            if ($fixes) { $ok = $false } else { $fixes = 'none yet' }
            Write-Host "$($package.name) $($package.version): $($finding.id), fixed in: $fixes"
        }
    }
    Write-Host "$($packages.Count) packages checked"
    return $ok
}

function Test-Code {
    # The same ruff version as in requirements-dev.txt.
    $version = (Select-String -Path (Join-Path $root 'requirements-dev.txt') -Pattern '^ruff==(\S+)').Matches[0].Groups[1].Value
    return Invoke-Docker (@('run', '--rm') + $repo + @("ghcr.io/astral-sh/ruff:$version", 'check', '--no-cache', '--select', 'S', 'app', 'scripts', 'migrations'))
}

function Test-Image {
    if ($ImageFolder) {
        $target = @('--input', '/image')
        $source = @('--volume', "$((Get-Item $ImageFolder).FullName):/image:ro")
    } else {
        if (-not (Invoke-Docker @('build', '--quiet', '--tag', $Image, $root))) { return $false }
        $target = @($Image)
        $source = @('--volume', '/var/run/docker.sock:/var/run/docker.sock')
    }
    $trivyImage = @('run', '--rm') + $cache + $source + $repo + @($Trivy, 'image', '--quiet', '--scanners', 'vuln', '--ignorefile', '.trivyignore.yaml')
    Write-Host 'All HIGH and CRITICAL findings, also without a fix (for information):'
    $shown = Invoke-Docker ($trivyImage + @('--severity', 'HIGH,CRITICAL', '--table-mode', 'detailed') + $target)
    Write-Host 'With a fix (must be empty):'
    return (Invoke-Docker ($trivyImage + $Gate + @('--ignore-unfixed', '--table-mode', 'detailed') + $target)) -and $shown
}

function Test-Config {
    $trivyConfig = @('run', '--rm') + $cache + $repo + @($Trivy, 'config', '--quiet', '--ignorefile', '.trivyignore.yaml', '--skip-dirs', '.venv', '--skip-dirs', '**/.terraform')
    Write-Host 'All findings (for information):'
    $ok = Invoke-Docker ($trivyConfig + '.')
    # The chart is rendered with its default values first, and then as it is really used.
    $chart = 'deploy/helm/rag-assistant'
    foreach ($values in @(@(), @('--helm-values', "$chart/values-local.yaml", $chart), @('--helm-values', "$chart/values-eks.yaml", $chart))) {
        $target = if ($values.Count) { $values } else { @('.') }
        Write-Host "HIGH and CRITICAL (must be empty): $target"
        $ok = (Invoke-Docker ($trivyConfig + $Gate + $target)) -and $ok
    }
    return $ok
}

$tests = [ordered]@{
    secrets      = ${function:Test-Secrets}
    dependencies = ${function:Test-Dependencies}
    code         = ${function:Test-Code}
    image        = ${function:Test-Image}
    config       = ${function:Test-Config}
}
if ($Scan -contains 'all') { $Scan = @($tests.Keys) }

$results = foreach ($name in $Scan) {
    Write-Host "`n=== $name ===" -ForegroundColor Cyan
    [pscustomobject]@{ Scan = $name; Result = $(if (& $tests[$name]) { 'PASS' } else { 'FAIL' }) }
}
$results | Format-Table -AutoSize | Out-Host
if (@($results | Where-Object { $_.Result -eq 'FAIL' }).Count -gt 0) { exit 1 }
exit 0
