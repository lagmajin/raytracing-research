[CmdletBinding(DefaultParameterSetName="Create")]
param(
    [Parameter(Mandatory, ParameterSetName="Create")][string]$Repository,
    [Parameter(Mandatory, ParameterSetName="Create")][string]$BodyFile,
    [string]$FromRepository,
    [Parameter(Mandatory, ParameterSetName="Show")][string]$Url,
    [Parameter(Mandatory)][string]$Title,
    [ValidateSet("Speedup", "Regression", "Counterexample", "Mismatch", "Other")]
    [string]$Finding = "Other",
    [switch]$NoColor
)

$ErrorActionPreference = "Stop"
function Get-GitHubRepositoryName([string]$Value) {
    if ($Value -match 'github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)') {
        return ($Matches[1] -replace '\.git$', '')
    }
    if ($Value -match '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$') { return $Value }
    return $null
}
$route = ""
if ($PSCmdlet.ParameterSetName -eq "Create") {
    if (-not $FromRepository) {
        $FromRepository = & git -C (Join-Path $PSScriptRoot '..') remote get-url origin
        if ($LASTEXITCODE -ne 0) { throw "Cannot determine the source repository" }
    }
    $sourceJson = & gh repo view $FromRepository --json nameWithOwner,visibility,url
    if ($LASTEXITCODE -ne 0) { throw "Cannot determine source repository visibility" }
    $source = $sourceJson | ConvertFrom-Json
    $targetJson = & gh repo view $Repository --json nameWithOwner,visibility
    if ($LASTEXITCODE -ne 0) { throw "Cannot determine destination repository visibility" }
    $target = $targetJson | ConvertFrom-Json
    $route = " [From $($source.nameWithOwner) | To $($target.nameWithOwner)]"
    if ($source.visibility -eq 'PUBLIC' -or $target.visibility -eq 'PRIVATE') {
        $from = "**From** [$($source.nameWithOwner)]($($source.url))"
    } else {
        $from = '**From** レンダリング研究の独立検証'
    }
    $temporaryBody = [IO.Path]::GetTempFileName()
    try {
        $body = [IO.File]::ReadAllText((Resolve-Path -LiteralPath $BodyFile))
        [IO.File]::WriteAllText($temporaryBody, "$from`n`n$body", [Text.UTF8Encoding]::new($false))
        $Url = & gh issue create --repo $Repository --title $Title --body-file $temporaryBody
        $createExit = $LASTEXITCODE
    } finally {
        Remove-Item -LiteralPath $temporaryBody -ErrorAction SilentlyContinue
    }
    if ($createExit -ne 0) {
        if ($NoColor) {
            [Console]::WriteLine("[ISSUE FAILED] $Repository - $Title")
        } else {
            [Console]::WriteLine("$([char]27)[31m[ISSUE FAILED]$([char]27)[0m $Repository - $Title")
        }
        throw "gh issue create failed"
    }
    $Url = ([string]$Url).Trim()
}
if ($Url -notmatch '^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(issues|pull)/[0-9]+/?$') {
    throw "Expected a GitHub issue or pull request URL. Check the creation output before retrying."
}
if (-not $route) {
    if (-not $FromRepository) {
        $FromRepository = & git -C (Join-Path $PSScriptRoot '..') remote get-url origin 2>$null
    }
    $sourceName = Get-GitHubRepositoryName ([string]$FromRepository)
    $targetName = Get-GitHubRepositoryName $Url
    if ($sourceName -and $targetName) { $route = " [From $sourceName | To $targetName]" }
}
$colors = @{
    Speedup = 32
    Regression = 31
    Counterexample = 35
    Mismatch = 33
    Other = 36
}
$kind = if ($Url -match '/pull/') { "PR" } else { "ISSUE" }
if (-not $route) { $route = "" }
if ($NoColor) {
    [Console]::WriteLine("[$kind][$Finding]$route $Title $Url")
} else {
    $esc = [char]27
    [Console]::WriteLine("${esc}[$($colors[$Finding])m[$kind][$Finding]${esc}[0m$route $Title ${esc}[36m$Url${esc}[0m")
}
