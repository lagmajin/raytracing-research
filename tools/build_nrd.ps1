$ErrorActionPreference = 'Stop'

$repo = 'https://github.com/NVIDIA-RTX/NRD.git'
$tag = 'v4.18.0'
$expected = '8f12a22fc90e6a3c7f5da4c9c3103633c842963a'
$root = Join-Path $PSScriptRoot '../out/nrd-v4.18.0'
$build = Join-Path $PSScriptRoot '../out/nrd-build'
$library = Join-Path $root '_Bin/Release/NRD.lib'
$nriLibrary = Join-Path $root '_Bin/Release/NRI.lib'
$nriRuntime = Join-Path $root '_Bin/Release/NRI.dll'

if (!(Test-Path -LiteralPath $root)) {
    git clone --depth 1 --branch $tag $repo $root
    if ($LASTEXITCODE) { throw 'NRD clone failed' }
}

$actual = git -C $root rev-parse HEAD
if ($LASTEXITCODE -or $actual -ne $expected) {
    throw "Unexpected NRD revision: $actual (expected $expected)"
}

cmake -S $root -B $build `
    -DNRD_STATIC_LIBRARY=ON `
    -DNRD_NRI=ON `
    -DNRD_EMBEDS_DXIL_SHADERS=ON
if ($LASTEXITCODE) { throw 'NRD CMake configure failed' }

cmake --build $build --config Release --target NRD
if ($LASTEXITCODE) { throw 'NRD Release build failed' }
if (!(Test-Path -LiteralPath $library)) { throw "NRD library missing: $library" }
cmake --build $build --config Release --target NRI
if ($LASTEXITCODE) { throw 'NRI Release build failed' }
if (!(Test-Path -LiteralPath $nriLibrary)) { throw "NRI import library missing: $nriLibrary" }
if (!(Test-Path -LiteralPath $nriRuntime)) { throw "NRI runtime missing: $nriRuntime" }

$item = Get-Item -LiteralPath $library
$nri = Get-Item -LiteralPath $nriRuntime
Write-Output "NRD $tag ($actual) built: $($item.Length) bytes at $($item.FullName)"
Write-Output "NRI v191 built: $($nri.Length) bytes at $($nri.FullName)"
