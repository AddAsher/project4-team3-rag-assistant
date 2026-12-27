<#
.SYNOPSIS
    Checks the Helm chart and the Terraform files, in Docker. CI uses this same script.

.DESCRIPTION
    helm       lint, render both values files, and validate the result against the Kubernetes API
    terraform  format, validate and test with a mocked AWS provider

    Nothing is deployed, and no AWS account is needed: after downloading the provider, Terraform runs
    without any network.

.EXAMPLE
    .\scripts\infra-check.ps1
    .\scripts\infra-check.ps1 -Check terraform
#>
param(
    [ValidateSet('all', 'helm', 'terraform')]
    [string] $Check = 'all'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$HelmImage = 'alpine/helm:4.3.3'
$Kubeconform = 'ghcr.io/yannh/kubeconform:v0.8.0@sha256:faffaf43f95aa6425306e1ab8d6fcad72acb9049158f38e574c085ea1ec0f64e'
$Terraform = 'hashicorp/terraform:1.17.3@sha256:6d6999dfef9c3b8c2e2b34bd13cd8c5f856b17565933d505c62add4893891a0f'
$KubernetesVersion = '1.36.1'

$root = Split-Path -Parent $PSScriptRoot

function Invoke-Docker([string] $Step, [string[]] $Arguments) {
    Write-Host "--- $Step" -ForegroundColor Cyan
    & docker @Arguments | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$Step failed" }
}

function Test-Helm {
    $volume = 'p4-infra-check'
    $charts = @('--volume', "${root}/deploy/helm:/charts:ro", '--volume', "${volume}:/out")
    try {
        foreach ($name in 'local', 'eks') {
            $values = "/charts/rag-assistant/values-$name.yaml"
            Invoke-Docker "helm lint ($name)" (@('run', '--rm') + $charts + @($HelmImage, 'lint', '/charts/rag-assistant', '--strict', '--values', $values))
            Invoke-Docker "helm template ($name)" (@('run', '--rm', '--entrypoint', 'sh') + $charts + @($HelmImage, '-c',
                    "helm template rag-assistant /charts/rag-assistant --namespace p4-rag --values $values > /out/$name.yaml"))
            Invoke-Docker "kubeconform ($name)" @('run', '--rm', '--volume', "${volume}:/out:ro", $Kubeconform,
                '-strict', '-summary', '-kubernetes-version', $KubernetesVersion, "/out/$name.yaml")
        }
    } finally {
        & docker volume rm --force $volume | Out-Null
    }
}

function Test-Terraform {
    # The provider goes in a volume and not in the repo. It is large, so it is kept for the next time.
    $run = @('run', '--rm', '--volume', "${root}/infra/terraform:/tf", '--volume', 'p4-terraform-data:/data',
        '--env', 'TF_DATA_DIR=/data', '--env', 'TF_IN_AUTOMATION=1', '--workdir', '/tf/envs/dev')
    $offline = $run + @('--network', 'none', $Terraform)
    Invoke-Docker 'terraform fmt' ($offline + @('fmt', '-check', '-diff', '-recursive', '/tf'))
    Invoke-Docker 'terraform init' ($run + @($Terraform, 'init', '-backend=false', '-input=false', '-lockfile=readonly'))
    Invoke-Docker 'terraform validate' ($offline + @('validate'))
    Invoke-Docker 'terraform test' ($offline + @('test'))
}

if ($Check -in 'all', 'helm') { Test-Helm }
if ($Check -in 'all', 'terraform') { Test-Terraform }
Write-Host 'All checks passed.' -ForegroundColor Green
