[CmdletBinding(DefaultParameterSetName="Create")]
param(
    [Parameter(Mandatory, ParameterSetName="Create")][string]$Repository,
    [Parameter(Mandatory, ParameterSetName="Create")][string]$BodyFile,
    [Parameter(Mandatory, ParameterSetName="Show")][string]$Url,
    [Parameter(Mandatory)][string]$Title,
    [ValidateSet("Speedup", "Regression", "Counterexample", "Mismatch", "Other")]
    [string]$Finding = "Other",
    [switch]$NoColor
)

$ErrorActionPreference = "Stop"
if ($PSCmdlet.ParameterSetName -eq "Create") {
    $Url = & gh issue create --repo $Repository --title $Title --body-file $BodyFile
    if ($LASTEXITCODE -ne 0) {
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
$colors = @{
    Speedup = 32
    Regression = 31
    Counterexample = 35
    Mismatch = 33
    Other = 36
}
$kind = if ($Url -match '/pull/') { "PR" } else { "ISSUE" }
if ($NoColor) {
    [Console]::WriteLine("[$kind][$Finding] $Title $Url")
} else {
    $esc = [char]27
    [Console]::WriteLine("${esc}[$($colors[$Finding])m[$kind][$Finding]${esc}[0m $Title ${esc}[36m$Url${esc}[0m")
}
