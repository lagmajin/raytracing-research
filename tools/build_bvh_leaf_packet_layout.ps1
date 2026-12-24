$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude /Itools /c tools/triangle_packet_kernel.cpp /Fo:out/triangle_packet_kernel.obj
if ($LASTEXITCODE) { throw "AVX2 triangle kernel compilation failed" }

cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude /Itools /c tools/bvh_leaf_packet_probe_full.cpp /Fo:out/bvh_leaf_packet_probe_full.obj
if ($LASTEXITCODE) { throw "full FaceData probe compilation failed" }
cl /nologo /O2 /MD /EHsc out/bvh_leaf_packet_probe_full.obj out/triangle_packet_kernel.obj build-x64/rtcore.lib /Fe:out/bvh_leaf_packet_probe_full.exe
if ($LASTEXITCODE) { throw "full FaceData probe link failed" }

cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude /Itools /c tools/bvh_leaf_packet_probe.cpp /Fo:out/bvh_leaf_packet_probe_compact.obj
if ($LASTEXITCODE) { throw "compact metadata probe compilation failed" }
cl /nologo /O2 /MD /EHsc out/bvh_leaf_packet_probe_compact.obj out/triangle_packet_kernel.obj build-x64/rtcore.lib /Fe:out/bvh_leaf_packet_probe_compact.exe
if ($LASTEXITCODE) { throw "compact metadata probe link failed" }

cl /nologo /O2 /MD /EHsc /std:c++17 /DRT_PACKET_NO_DET /Iinclude /Itools /c tools/bvh_leaf_packet_probe.cpp /Fo:out/bvh_leaf_packet_probe_nodet.obj
if ($LASTEXITCODE) { throw "recomputed determinant probe compilation failed" }
cl /nologo /O2 /MD /EHsc out/bvh_leaf_packet_probe_nodet.obj out/triangle_packet_kernel.obj build-x64/rtcore.lib /Fe:out/bvh_leaf_packet_probe_nodet.exe
if ($LASTEXITCODE) { throw "recomputed determinant probe link failed" }
