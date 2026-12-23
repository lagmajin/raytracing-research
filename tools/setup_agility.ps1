param(
    [string]$Root = (Join-Path $PSScriptRoot "../build-agility/deps"),
    [switch]$WithWarp
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $Root | Out-Null
$Root = (Resolve-Path -LiteralPath $Root).Path

$packages = @(
    @{
        Name = "agility"; Directory = "sdk"
        Url = "https://api.nuget.org/v3-flatcontainer/microsoft.direct3d.d3d12/1.722.1-preview/microsoft.direct3d.d3d12.1.722.1-preview.nupkg"
        Sha256 = "FB20DCBE0FE51E489B0C3985FD8F7E4010E493153BBD99725C466A4B4932DA16"
        Check = "build/native/bin/x64/D3D12Core.dll"
    },
    @{
        Name = "dxc"; Directory = "dxc"
        Url = "https://api.nuget.org/v3-flatcontainer/microsoft.direct3d.dxc/1.10.2605.37-preview/microsoft.direct3d.dxc.1.10.2605.37-preview.nupkg"
        Sha256 = "8CF5EC1A8ABB832DE43251BAE1FFCEC89B22240677C599C38D30A18DEE2F4DE6"
        Check = "build/native/bin/x64/dxc.exe"
    }
)
if ($WithWarp) {
    $packages += @{
        Name = "warp"; Directory = "warp"
        Url = "https://api.nuget.org/v3-flatcontainer/microsoft.direct3d.warp/1.65535.22-preview/microsoft.direct3d.warp.1.65535.22-preview.nupkg"
        Sha256 = "0752D47849B669E0A56615B9142706B29AC10773B761C0E99432CEBA347870E2"
        Check = "build/native/bin/x64/d3d10warp.dll"
    }
}

foreach ($package in $packages) {
    $archive = Join-Path $Root ($package.Name + ".nupkg")
    if (-not (Test-Path -LiteralPath $archive)) {
        & curl.exe --fail --location --retry 3 --output $archive $package.Url
        if ($LASTEXITCODE -ne 0) { throw "Download failed: $($package.Name)" }
    }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $package.Sha256) {
        throw "SHA256 mismatch: $archive"
    }
    $directory = Join-Path $Root $package.Directory
    $checkFile = Join-Path $directory $package.Check
    if (-not (Test-Path -LiteralPath $checkFile)) {
        if (Test-Path -LiteralPath $directory) { throw "Incomplete directory already exists: $directory" }
        New-Item -ItemType Directory -Path $directory | Out-Null
        & tar.exe -xf $archive -C $directory
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $checkFile)) {
            throw "Extraction failed: $archive"
        }
    }
    Write-Output "$($package.Name): $directory"
}
