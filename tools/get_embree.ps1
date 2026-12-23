# Intel Embree release archive, kept outside version control.
$ErrorActionPreference = 'Stop'
$version = '4.5.0'
$archive = "embree-$version.x64.windows.zip"
$hash = '06771c1463008e2fac2c9ae165902de302946f70b1b0fd21f91c55a4c88683f6'
$out = Join-Path $PSScriptRoot '../out'
$zip = Join-Path $out $archive
$dest = Join-Path $out 'embree450'
if (!(Test-Path -LiteralPath $zip)) {
    New-Item -ItemType Directory -Path $out -Force | Out-Null
    gh release download "v$version" -R RenderKit/embree -p $archive -D $out
    if ($LASTEXITCODE) { throw 'Embree download failed' }
}
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash -ne $hash) {
    throw 'Unexpected Embree archive digest'
}
if (!(Test-Path -LiteralPath $dest)) {
    Expand-Archive -LiteralPath $zip -DestinationPath $dest
}
foreach ($file in 'include/embree4/rtcore.h','bin/embree4.dll','bin/tbb12.dll','lib/embree4.lib') {
    if (!(Test-Path -LiteralPath (Join-Path $dest $file))) { throw "Missing $file in $dest" }
}
Write-Output (Resolve-Path $dest).Path
