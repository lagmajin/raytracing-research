$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude tools/depth_snapshot_workers.cpp build-x64/rtcore.lib /Fo:out/depth_snapshot_workers.obj /Fe:out/depth_snapshot_workers.exe
if ($LASTEXITCODE) { throw "Depth snapshot worker probe compilation failed" }
