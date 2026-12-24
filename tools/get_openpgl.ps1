$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
New-Item -ItemType Directory -Force out | Out-Null
if (!(Test-Path out/openpgl-v071/.git)) {
    git clone --depth 1 --branch v0.7.1 https://github.com/OpenPathGuidingLibrary/openpgl.git out/openpgl-v071
    if ($LASTEXITCODE) { throw "OpenPGL clone failed" }
}
$revision = git -C out/openpgl-v071 rev-parse HEAD
if ($revision -ne "5c50cd7a331647a69e28cc8a19ff204039cbe78d") { throw "Unexpected OpenPGL revision" }
if (!(Test-Path out/oneapi-tbb-2023.3.0-win.zip)) {
    Invoke-WebRequest https://github.com/oneapi-src/oneTBB/releases/download/v2023.3.0/oneapi-tbb-2023.3.0-win.zip -OutFile out/oneapi-tbb-2023.3.0-win.zip
}
$hash = (Get-FileHash out/oneapi-tbb-2023.3.0-win.zip -Algorithm SHA256).Hash
if ($hash -ne "32E7058375B7AAEC78C4720D161A707E29148545137C9B1972602690BBC3D4D2") { throw "Unexpected TBB archive hash" }
if (!(Test-Path out/tbb-openpgl/oneapi-tbb-2023.3.0)) {
    Expand-Archive out/oneapi-tbb-2023.3.0-win.zip -DestinationPath out/tbb-openpgl
}
$tbb = (Resolve-Path out/tbb-openpgl/oneapi-tbb-2023.3.0).Path.Replace("\","/")
cmake -S out/openpgl-v071 -B out/openpgl-build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DOPENPGL_TBB_ROOT=$tbb"
if ($LASTEXITCODE) { throw "CMake configure failed" }
cmake --build out/openpgl-build -j 6 *> out/openpgl-build.log
if ($LASTEXITCODE) { throw "OpenPGL build failed; see out/openpgl-build.log" }
cl /nologo /O2 /EHsc /std:c++17 /Iout/openpgl-v071/openpgl/include /Iout/openpgl-build/openpgl/include /Iout/openpgl-build/openpgl/include/openpgl tools/openpgl_probe.cpp out/openpgl-build/openpgl/openpgl.lib /Fo:out/openpgl_probe.obj /Fe:out/openpgl_probe.exe
if ($LASTEXITCODE) { throw "Probe compilation failed" }
