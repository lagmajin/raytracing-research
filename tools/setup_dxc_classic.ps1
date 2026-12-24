$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$folder = Join-Path $root 'out/dxc-v1.8.2505.1'
New-Item -ItemType Directory -Force $folder | Out-Null
$archive = Join-Path $folder 'dxc_2025_07_14.zip'
$url = 'https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.8.2505.1/dxc_2025_07_14.zip'
$sha256 = '9ad895a6b039e3a8f8c22a1009f866800b840a74b50db9218d13319e215ea8a4'
if (!(Test-Path -LiteralPath $archive)) {
    & curl.exe -fL --retry 2 -o $archive $url
    if ($LASTEXITCODE -ne 0) { throw 'DXC download failed' }
}
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $sha256) {
    throw 'DXC SHA256 mismatch'
}
Expand-Archive -LiteralPath $archive -DestinationPath (Join-Path $folder 'sdk') -Force
& (Join-Path $folder 'sdk/bin/x64/dxc.exe') --version
if ($LASTEXITCODE -ne 0) { throw 'DXC version check failed' }
