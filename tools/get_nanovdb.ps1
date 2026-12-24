$ErrorActionPreference = 'Stop'
$root = Join-Path $PSScriptRoot '../out/openvdb-v14'
$expected = 'ecae2bda85744412b0cd47e1b8e1e4e76beb7b88'
if (!(Test-Path -LiteralPath $root)) {
    git clone --filter=blob:none --sparse --depth 1 --branch v14.0.0 https://github.com/AcademySoftwareFoundation/openvdb.git $root
    if ($LASTEXITCODE) { throw 'OpenVDB clone failed' }
    git -C $root sparse-checkout set nanovdb
    if ($LASTEXITCODE) { throw 'NanoVDB sparse checkout failed' }
}
$actual = git -C $root rev-parse HEAD
if ($LASTEXITCODE -or $actual -ne $expected) { throw "Unexpected OpenVDB revision: $actual" }
if (!(Test-Path -LiteralPath (Join-Path $root 'nanovdb/nanovdb/tools/GridBuilder.h'))) {
    throw 'NanoVDB headers missing'
}
Write-Output (Resolve-Path (Join-Path $root 'nanovdb')).Path
