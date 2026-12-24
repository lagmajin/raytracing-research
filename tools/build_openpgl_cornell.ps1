$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
cl /nologo /O2 /MD /EHsc /std:c++17 /Iinclude /Iout/openpgl-v071/openpgl/include /Iout/openpgl-build/openpgl/include /Iout/openpgl-build/openpgl/include/openpgl tools/openpgl_cornell_probe.cpp build-x64/rtcore.lib out/openpgl-build/openpgl/openpgl.lib /Fo:out/openpgl_cornell_probe.obj /Fe:out/openpgl_cornell_probe.exe
if ($LASTEXITCODE) { throw "Cornell probe compilation failed" }
