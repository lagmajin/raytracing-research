$ErrorActionPreference = 'Stop'
$manifestPath = Join-Path $PSScriptRoot '../docs/sources.json'
$manifest = Get-Content -Raw $manifestPath | ConvertFrom-Json
$changed = $false
foreach ($repo in $manifest.repositories) {
    $sha = gh api "repos/$($repo.name)/commits/$($repo.branch)" --jq '.sha'
    if ($LASTEXITCODE -ne 0) { throw "Cannot read $($repo.name)" }
    if ($sha -ne $repo.commit) {
        Write-Output "$($repo.name) changed: $($repo.commit) -> $sha"
        $changed = $true
    } else {
        Write-Output "$($repo.name) unchanged"
    }
}
if ($changed) { exit 1 }
