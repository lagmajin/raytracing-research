$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude /Itools /c tools/triangle_packet_kernel.cpp /Fo:out/triangle_packet_kernel.obj
if ($LASTEXITCODE) { throw "triangle kernel compilation failed" }
foreach ($width in @(4,8,16)) {
    $object = "out/bvh_leaf_aosoa$width.obj"
    $exe = "out/bvh_leaf_aosoa$width.exe"
    cl /nologo /O2 /MD /EHsc /std:c++17 "/DRT_LEAF_WIDTH=$width" /Iinclude /Itools /c tools/bvh_leaf_aosoa_probe.cpp "/Fo:$object"
    if ($LASTEXITCODE) { throw "AoSoA$width probe compilation failed" }
    cl /nologo /O2 /MD /EHsc $object out/triangle_packet_kernel.obj build-x64/rtcore.lib "/Fe:$exe"
    if ($LASTEXITCODE) { throw "AoSoA$width probe link failed" }
}
