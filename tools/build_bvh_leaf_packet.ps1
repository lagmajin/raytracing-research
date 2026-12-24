$ErrorActionPreference="Stop"
Set-Location (Join-Path $PSScriptRoot "..")
cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude /Itools /c tools/bvh_leaf_packet_probe.cpp /Fo:out/bvh_leaf_packet_probe.obj
if ($LASTEXITCODE) { throw "probe compile failed" }
cl /nologo /O2 /MD /EHsc /std:c++17 out/bvh_leaf_packet_probe.obj out/triangle_packet_kernel.obj build-x64/rtcore.lib /Fe:out/bvh_leaf_packet_probe.exe
if ($LASTEXITCODE) { throw "probe link failed" }
