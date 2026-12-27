<#
Small client update workflow. The public display version stays unchanged while
the internal candidate sequence is incremented automatically.

Prepare, test, commit, push and show the release plan:
  .\release-small-update.ps1 -Message "Fix quotation layout" -Tests @('tests/test_quote_customer_layout.py')

Run the complete workflow including production publication:
  .\release-small-update.ps1 -Message "Fix quotation layout" -Tests @('tests/test_quote_customer_layout.py') -Publish
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$Message,

    [string[]]$Tests = @('tests'),

    [switch]$Publish
)

$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot
$sourceRelative = 'KulonTool_Source_0.0.1'
$source = Join-Path $repo $sourceRelative
$python = Join-Path $repo 'docs/handover-audit/stage3-workspace/build-baseline/candidate-env-20261022T090111382/Scripts/python.exe'
$release = Join-Path $repo 'release.ps1'
$versionFiles = @(
    (Join-Path $source 'version.py'),
    (Join-Path $source 'tools/build_server_client.py'),
    (Join-Path $source 'packaging/server_client_installer.py')
)

function Invoke-Git {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
    & git @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "git $($Arguments -join ' ') failed with exit code $LASTEXITCODE"
    }
}

function Read-CandidateSequence {
    param([string]$Path)
    $text = [IO.File]::ReadAllText($Path)
    $values = @(
        [regex]::Matches($text, '0\.0\.3-server-candidate(\d+)') |
            ForEach-Object { [int]$_.Groups[1].Value } |
            Sort-Object -Unique
    )
    if ($values.Count -ne 1) {
        throw "Expected one candidate sequence in $Path; found: $($values -join ', ')"
    }
    return $values[0]
}

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Approved build Python was not found: $python"
}
if (-not (Test-Path -LiteralPath $release -PathType Leaf)) {
    throw "Release entry point was not found: $release"
}

Push-Location $repo
$originalVersionText = @{}
$committed = $false
try {
    $branch = (& git rev-parse --abbrev-ref HEAD).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read the current Git branch.' }
    if ($branch -ne 'codex/private-development') {
        throw "Small updates must be released from codex/private-development; current branch: $branch"
    }

    $changed = @(
        & git diff --name-only
        & git diff --cached --name-only
        & git ls-files --others --exclude-standard
    ) | Where-Object { $_ } | Sort-Object -Unique
    $outside = @(
        $changed | Where-Object {
            -not $_.StartsWith($sourceRelative + '/', [StringComparison]::OrdinalIgnoreCase) -and
            $_ -ne 'release-small-update.ps1'
        }
    )
    if ($outside.Count) {
        throw "Unrelated changes are present. Commit or set them aside first:`n$($outside -join "`n")"
    }
    if (-not ($changed | Where-Object { $_.StartsWith($sourceRelative + '/', [StringComparison]::OrdinalIgnoreCase) })) {
        Write-Host 'No uncommitted application files were found; the current committed HEAD will be prepared as the next candidate.'
    }

    $sequences = @($versionFiles | ForEach-Object { Read-CandidateSequence $_ } | Sort-Object -Unique)
    if ($sequences.Count -ne 1) {
        throw "Candidate metadata is inconsistent: $($sequences -join ', ')"
    }
    $currentSequence = $sequences[0]
    $nextSequence = $currentSequence + 1
    $oldCandidate = "0.0.3-server-candidate$currentSequence"
    $newCandidate = "0.0.3-server-candidate$nextSequence"

    foreach ($path in $versionFiles) {
        $text = [IO.File]::ReadAllText($path)
        $originalVersionText[$path] = $text
        $updated = $text.Replace($oldCandidate, $newCandidate)
        if ($updated -eq $text) { throw "Candidate metadata was not updated in $path" }
        [IO.File]::WriteAllText($path, $updated, [Text.UTF8Encoding]::new($false))
    }
    Write-Host "Internal release sequence: candidate$currentSequence -> candidate$nextSequence"
    Write-Host 'The public Kulon Tool version is unchanged.'

    Push-Location $source
    try {
        Write-Host "Running tests: $($Tests -join ', ')"
        & $python -m pytest -q @Tests
        if ($LASTEXITCODE -ne 0) { throw "Tests failed with exit code $LASTEXITCODE" }
    }
    finally {
        Pop-Location
    }

    Invoke-Git diff --check
    Invoke-Git add -- $sourceRelative 'release-small-update.ps1'
    Invoke-Git commit -m $Message
    $committed = $true
    Invoke-Git push origin $branch
    Invoke-Git fetch origin

    $sync = (& git rev-list --left-right --count "HEAD...origin/$branch").Trim()
    if ($LASTEXITCODE -ne 0 -or $sync -notmatch '^0\s+0$') {
        throw "Local and remote branches are not synchronized: $sync"
    }

    & $release -Mode plan
    if ($LASTEXITCODE -ne 0) { throw "Release plan failed with exit code $LASTEXITCODE" }

    if ($Publish) {
        & $release -Mode publish
        if ($LASTEXITCODE -ne 0) { throw "Release failed with exit code $LASTEXITCODE" }
    }
    else {
        Write-Host ''
        Write-Host "Committed and pushed candidate$nextSequence. No production publication was performed."
        Write-Host 'After checking the plan, publish this prepared commit with: .\release.ps1 -Mode publish'
    }
}
catch {
    if (-not $committed) {
        foreach ($path in $originalVersionText.Keys) {
            [IO.File]::WriteAllText($path, $originalVersionText[$path], [Text.UTF8Encoding]::new($false))
        }
    }
    throw
}
finally {
    Pop-Location
}
