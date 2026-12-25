# DXR 影交差の stage ablation

RTX 3060 上で、動的 no-stats、静的 no-stats、影交差をコンパイル時に除いた ablation を比較した。影交差なし shader は各 surface direct-light sample を遮蔽チェックなしに可視として加算し、BVH traversal を行わない。これは意図的に biased な stage ablation で、出力画像は**画質・MSE比較に使わない**。記録した ablation image delta は変化量の確認だけを目的とする。

## 条件と結果

Windows x64、RTX 3060 12 GiB、driver 610.88、DXR 1.1 inline、DXC 1.8.2505.32、cs_6_5/O3。Cornell と36灯 many_lights、64² / 256² / 512²、32 spp、深度6、camera strata、seed 317/541/809/1009/1327。各 seed で3 modeを順序交替し、各プロセス内で11回 resident dispatch。全レンダーは `--no-stats`。shadow ablation は追加で `--static-no-stats --ablate-no-shadow-traversal` を指定する。時間表は全 seed・resident repetition のpaired ratios中央値。生JSONには各 dispatch timestamp、提出壁時間、PSO / AS / process時間と画像差を保存。

|scene|size|dynamic no-stats ms|static no-stats ms|shadow ablation ms|static / dynamic|ablation / static|
|---|---:|---:|---:|---:|---:|---:|
|Cornell|64|1.281|1.240|0.905|0.968|0.727|
|Cornell|256|7.088|7.031|5.121|0.962|0.735|
|Cornell|512|26.761|25.854|19.166|0.963|0.744|
|36灯|64|1.264|1.221|0.887|0.967|0.726|
|36灯|256|5.131|4.810|3.287|0.939|0.738|
|36灯|512|19.180|17.859|13.313|0.938|0.726|

static no-stats と dynamic no-stats は全30 seed / resolution組で画素が完全一致。DXIL は dynamic 73,032 B、static 71,632 B、ablation 69,844 B。ablation の静的 no-stats dispatch 比は0.726〜0.744で、現在の shader / GPU では shadow visibility stage と関連する制御を外すとdispatchが約25.6〜27.4%短い。これは純粋な BVH交差命令の単独時間ではなく、分岐、依存関係、shader occupancy変更を含む上限推定。実際に不偏な高速化でこの全量を得られるわけではない。

ablation 画像の static 版からの absolute RGB RMSE中央値は Cornell 0.0570〜0.0579、many_lights 0.0432〜0.0457。これは画質指標ではない。見えない光源の直接寄与を加えるため通常のレンダリング結果ではないことを示す診断値。

## 検証と再現

Release DXR build 成功。静的 ablation option は `--no-stats --static-no-stats` がないと拒否される。benchmark は mode metadata を照合し、dynamic/static の画像完全一致を各 seed で検査する。再現には RTX 3060 用 Release build と固定 DXC を用意し、次を実行する。

```powershell
./.venv/Scripts/python.exe tools/bench_dxr_shadow_stage_ablation.py
```

[全30条件の生データ](measurements/dxr3060-shadow-stage-raw.json)と[集計](measurements/dxr3060-shadow-stage-summary.json)。

## RTX 4070 Ti での再測定

同じablationを現行の RTX 4070 Ti / driver 621.47 / Windows 10 / DXC 1.9.0.5180、DXR 1.1 inline、Release buildで実行した。Cornell・many_lights、64²/256²/512²、32 spp、深さ6、seed 317/541/809/1009/1327。modeごと各seedで11回resident dispatchし、seed内・process内のtimestamp ratioを階層bootstrapした。GPU dispatch時間だけを比較し、AS build、PSO、readbackを含めない。

|scene|size|dynamic no-stats ms|static no-stats ms|shadow ablation ms|static/dynamic [95%]|ablation/static [95%]|
|---|---:|---:|---:|---:|---:|---:|
|Cornell|64|0.823|0.799|0.580|0.969 [0.968, 0.971]|0.727 [0.724, 0.734]|
|Cornell|256|2.599|2.528|1.842|0.971 [0.966, 0.978]|0.731 [0.723, 0.736]|
|Cornell|512|7.687|7.504|5.395|0.974 [0.968, 1.064]|0.720 [0.661, 0.724]|
|36灯|64|0.856|0.828|0.599|0.969 [0.969, 0.970]|0.720 [0.718, 0.726]|
|36灯|256|1.765|1.707|1.241|0.966 [0.961, 0.972]|0.727 [0.725, 0.730]|
|36灯|512|5.271|5.570|3.787|1.052 [0.963, 1.059]|0.743 [0.677, 0.745]|

static no-stats と dynamic no-stats の画像は全30 seed/解像度で一致した。shadow ablation / static no-stats のratioは0.720〜0.743で区間も1を下回る。visibilityを全て可視と仮定し、shadow traversalとその周辺制御を外すと、この条件ではdispatchが約26〜28%短い。ただし交差判定命令だけの費用ではなく、分岐・依存関係・occupancyも変わる。遮蔽を無視する画像のstatic版からのRGB RMSE中央値はCornell 0.0570〜0.0579、36灯0.0432〜0.0457であり、これは画質指標ではなく意図した出力差の確認値である。偏ったablationの短縮分を、不偏な実装で回収できるとは限らない。

raw rowsに保存した、各processで一度だけのGPU AS build timestampも確認した。5 seedの中央値はCornellで64²/256²/512²が各modeとも約0.160〜0.175 ms、many_lightsでは約0.203〜0.232 msだった。解像度を上げてもほぼ一定であり、この範囲では画面解像度よりsceneのAS内容が主な差となる。ただし5点のseed間分布で、resident dispatchの反復値でもなく、AS構築の最適化効果や統計的有意差を示す比較ではない。mode間の差も小さく、ここからAS build高速化を主張しない。

前回のablation時点ではNsight Graphics/Systemsがなく、GPU counterやRT live-state spillは未確認だった。Nsight Systemsを導入した単一captureの追加結果を次節に記録する。動的/静的shaderの差も大半の条件で約3%以内だが、36灯512²は区間が1を含み、差を判定できなかった。[4070 Tiの全30条件](measurements/dxr4070-shadow-stage-raw.json)と[階層bootstrap集計](measurements/dxr4070-shadow-stage-summary.json)。

再現:

```powershell
python tools/bench_dxr_shadow_stage_ablation.py --build build --out out/dxr-shadow-stage-4070 --sizes 64 256 512 --spp 32 --repeats 11
```

## Nsight Systems のDX12 command-list trace

Nsight Systems 2025.6.3.343、RTX 4070 Ti / driver 621.47で、Cornell 64×64・64 spp・depth 8・seed 801・`--resident 11`を一度captureした。profilingを通した単一runなので、前節の非profiling時間表へ混ぜない。

DX12 API traceには`Dispatch` 15 calls、`BuildRaytracingAccelerationStructure` 3 calls、`GetRaytracingAccelerationStructurePrebuildInfo` 3 callsが現れた。CPU API durationの合計はそれぞれ0.0576 ms、0.1390 ms、39.52 ms。これはCPU側API区間でGPU stage timeではない。GPU workloadは非ゼロ14件、中央値2.177 ms、範囲2.175–2.476 msだった。

`dx12_gpu_marker_sum` reportはデータを返さず、PIX GPU markersがないためGPU workloadをAS build・ray tracing dispatch・readbackへ切り分けられない。Nsight SystemsではD3D12 API callとGPU command-list workloadを見られたが、RT shaderのactive threads、cache throughput、live-state spill countersは取れない。これらはNsight Graphics Shader Profilerで別にcaptureする必要がある。再現コマンド:

```powershell
& 'C:/Program Files/NVIDIA Corporation/Nsight Systems 2025.6.3/target-windows-x64/nsys.exe' profile --trace=dx12 --dx12-gpu-workload=individual --stats=true --output=out/nsys-cornell build/rt_dxr.exe scenes/cornell.rt out/nsys-cornell.pfm 64 801 8 --resident 11
```

この環境にはNsight Visual Studio Edition 2026.1もあるが、同梱ヘルプのinstall/setupではGraphics Range ProfilingとFrame DebuggingはNsight Graphicsを使うと明記されている。Nsight Graphics本体はインストール一覧に見つからなかった。Nsight Compute 2026.1はCUDA kernel profilerとして案内されており、DXRの代替計測器にはならない。したがってRT shader lane activity、cache counter、spill bytesの測定は未実施のまま保留する。

### WinPixEventRuntimeでPIX区間を付けた追試

`dx12-annotations`をtrace対象に含めないとPIX command-list rangeが収集されないことが分かった。MicrosoftのWinPixEventRuntime 1.0.240308001 NuGet（MIT）を任意の外部ディレクトリへ展開し、計測ビルドだけ `RT_PIX_EVENT_RUNTIME_DIR` を指定する。packageやDLLはrepositoryへ含めない。CMake optionが有効な場合に限り、AS、dispatch、output copyにPIX rangeを付ける。

```powershell
cmake -S . -B build -DRT_PIX_EVENT_RUNTIME_DIR=V:/path/to/WinPixEventRuntime
cmake --build build --target rt_dxr -j 8
& 'C:/Program Files/NVIDIA Corporation/Nsight Systems 2025.6.3/target-windows-x64/nsys.exe' profile --trace=dx12-annotations --dx12-gpu-workload=individual --stats=true --output=out/nsys-cornell-pix build/rt_dxr.exe scenes/cornell.rt out/nsys-cornell-pix.pfm 64 801 8 --resident 11
```

RTX 4070 Ti / driver 621.47、Cornell 64²・64 spp・depth 8・seed 801・resident 11の一capture。`dx12_gpu_marker_sum` がGPUの非ゼロcommand-list PIX rangeを14件返した。

|GPU PIX range|instances|中央値 ms|範囲 ms|
|---|---:|---:|---:|
|Ray tracing dispatch|14|2.168415|2.165966–2.454549|
|Output readback copies|14|0.002720|0.002304–0.005504|

`dx12_pix_sum` のCPU rangeは、Ray tracing dispatchが15件・中央値3.568 µs・範囲1.820–16.101 µs、Output readback copiesが15件・中央値3.302 µs・範囲2.034–9.408 µsだった。親の `Acceleration structure build` CPU rangeは32.778 msで、子rangeとしてBLAS 2件（平均61.258 µs）とTLAS 1件（16.936 µs）が入るため、合算しない。

GPU PIX summaryにはAS build rangeが出なかった。ASのGPU timestamp queryは別経路で、同じseed / inputのinstrumented non-profile runで `gpu_as_build_ms=0.17408`、`gpu_dispatch_ms=2.17293`。NsightのPIX markerとアプリtimestampは別のcapture・測り方として扱う。`dx12_gpu_marker_sum` はAS rangeを返さず、GPU内のAS build区間は未分離のまま。GPU lane activity、cache counters、RT live-state spillも未測定。

PIX on/off Release buildでPFMのSHA-256は一致した。これはmarker有効化による出力変更がないことを示すが、marker overheadの時間比較ではない。GPU marker rangeは14件が非ゼロ、profile captureは1回のため、ここではstageの見え方と範囲の確認に使い、既存resident benchmarkの中央値へ混ぜない。
