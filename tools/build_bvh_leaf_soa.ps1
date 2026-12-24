$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude /Itools /c tools/triangle_packet_kernel.cpp /Fo:out/triangle_packet_kernel.obj
if ($LASTEXITCODE) { throw "triangle kernel compilation failed" }
cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude /Itools /c tools/bvh_leaf_soa_probe.cpp /Fo:out/bvh_leaf_soa_probe.obj
if ($LASTEXITCODE) { throw "global SoA probe compilation failed" }
cl /nologo /O2 /MD /EHsc out/bvh_leaf_soa_probe.obj out/triangle_packet_kernel.obj build-x64/rtcore.lib /Fe:out/bvh_leaf_soa_probe.exe
if ($LASTEXITCODE) { throw "global SoA probe link failed" }
