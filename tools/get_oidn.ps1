$ErrorActionPreference = 'Stop'
$out = Join-Path $PSScriptRoot '../out'
$archive = Join-Path $out 'oidn-2.5.1.x64.windows.zip'
$dest = Join-Path $out 'oidn251'
$expected = 'f11f91bc072a5e3a564515724cb72ab8fcfbc445c84a84c197ff9b16cc01396f'
New-Item -ItemType Directory -Path $out -Force | Out-Null
if (!(Test-Path -LiteralPath $archive)) {
    gh release download v2.5.1 -R RenderKit/oidn -p 'oidn-2.5.1.x64.windows.zip' -D $out
    if ($LASTEXITCODE) { throw 'OIDN download failed' }
}
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {
    throw 'Unexpected OIDN archive digest'
}
if (!(Test-Path -LiteralPath $dest)) { Expand-Archive -LiteralPath $archive -DestinationPath $dest }
$root = Join-Path $dest 'oidn-2.5.1.x64.windows'
foreach ($file in 'include/OpenImageDenoise/oidn.h','lib/OpenImageDenoise.lib','bin/OpenImageDenoise.dll') {
    if (!(Test-Path -LiteralPath (Join-Path $root $file))) { throw "Missing $file" }
}
Write-Output (Resolve-Path $root).Path
