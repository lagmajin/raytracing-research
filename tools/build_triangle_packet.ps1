$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
New-Item -ItemType Directory -Force out | Out-Null
cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude /Itools /c tools/triangle_packet_kernel.cpp /arch:AVX2 /fp:strict /Fo:out/triangle_packet_kernel.obj
if ($LASTEXITCODE) { throw "AVX2 triangle kernel compilation failed" }
cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude /Itools /c tools/triangle_packet_probe.cpp /Fo:out/triangle_packet_probe.obj
if ($LASTEXITCODE) { throw "Triangle probe compilation failed" }
cl /nologo /O2 /MD /EHsc /std:c++17 out/triangle_packet_probe.obj out/triangle_packet_kernel.obj build-x64/rtcore.lib /Fe:out/triangle_packet_probe.exe
if ($LASTEXITCODE) { throw "Triangle probe link failed" }
