param(
    [ValidateSet('plan','prepare','publish','verify')][string]$Mode = 'plan',
    [ValidateSet('auto','client','backend','combined')][string]$Scope = 'auto',
    [string]$Ref = 'HEAD',
    [string]$Manifest = '',
    [string]$BackendJob = '',
    [string]$ClientBaseline = '',
    [switch]$WritingPaused
)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot 'docs/handover-audit/stage3-workspace/build-baseline/candidate-env-20261109/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Approved build Python was not found.' }
$env:PYTHONIOENCODING = 'utf-8'
$arguments = @('-B', (Join-Path $PSScriptRoot 'tools/release/release_client.py'), '--mode', $Mode, '--scope', $Scope, '--ref', $Ref)
if ($Manifest) { $arguments += @('--manifest', $Manifest) }
if ($BackendJob) { $arguments += @('--backend-job', $BackendJob) }
if ($ClientBaseline) { $arguments += @('--client-baseline', $ClientBaseline) }
if ($WritingPaused) { $arguments += '--writing-paused' }
& $python @arguments
if ($LASTEXITCODE -ne 0) { throw "Release stopped with exit code $LASTEXITCODE. See the printed log directory." }
