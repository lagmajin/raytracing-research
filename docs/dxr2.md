# DXR 2.0 と Agility SDK の検証

2026-12-23 時点で Microsoft のプレビュー仕様を対象にした検証。SDK 1.722.1-preview と DXC 1.10.2605.37-preview を固定する。
DXR 2.0 の CLAS と PTLAS は、SDK の導入に加えてアダプターとドライバーの機能公開が必要になる。

## Capability probe update

Windows SDK 10.0.26100 の通常ビルドには `rt_dxr_tier_caps` があり、`D3D12_FEATURE_D3D12_OPTIONS5` から DXR 1.1/1.2 を確認する。これは機能照会専用であり、レンダラーがDXR 1.2固有のSER/OMM経路を実行するという意味ではない。`--require-tier 1.1` または `--require-tier 1.2` は足りないtierなら終了コード3で失敗し、通常 runtimeで `--require-tier 2.0` を指定した場合もプレビューprobeが必要と明示して終了する。

`rt_dxr_caps` は app-local Agility SDK 1.722.1-preview を使うprobeである。`--require-tier 1.2` は通常のOPTIONS5 queryだけを行い、実験機能を有効にしない。`--require-tier 2.0` の場合だけ `D3D12EnableExperimentalFeatures` と `ID3D12Device16::CheckFeatureSupport1(OPTIONS_RAYTRACING2)` を呼び、CLAS/PTLASの公開を確認する。プレビューruntime/headersの組み合わせが合わない、実験機能が有効化できない、tier2機能がない場合は終了コード3になる。`--no-experimental` は実験機能有効化を省く negative control である。従来の `--require-dxr2` は2.0要求の互換別名。

RTX 4070 Ti、driver 621.47で実機照会した結果は次のとおり。通常の `C:\WINDOWS\SYSTEM32\D3D12Core.dll` でも tier 1.2、Agility 1.722.1-preview app-local runtimeでも tier 1.2だった。preview probeでは `EnableExperimentalFeatures=0x0`、`OptionsRaytracing2=0x0`、`ClustersAndPTLASSupported=1`。同じprobeの `--no-experimental` negative controlは tier 2.0要求を終了コード3で拒否した。Capability probeだけを実行し、描画・TDR既知経路の実行や時間計測は行っていない。

```powershell
cmake --build build --config Release --target rt_dxr_tier_caps
.\build\rt_dxr_tier_caps.exe --require-tier 1.2
cmake --build build-agility --config Release --target rt_dxr_caps
.\build-agility\rt_dxr_caps.exe --require-tier 2.0
.\build-agility\rt_dxr_caps.exe --require-tier 2.0 --no-experimental
```

最後のコマンドは対応環境で意図的に終了コード3を返す。2.0の描画経路は引き続きpreview runtime、対応driver、Developer Modeが必要になり得る。標準probeが1.2を報告しても、preview固有のCLAS/PTLASは有効にならない。

## 実装範囲

- `rt_dxr_caps` は app-local の D3D12Core を読み込み、実験機能の有効化、DXR Tier、`OptionsRaytracing2` を確認する。
- `rt_dxr_agility` は従来の BLAS/TLAS と、三角形から CLAS を作り Cluster BLAS にまとめる経路を持つ。球は従来の手続き的交差を使う。
- クラスタ経路は最大 42 面を入力順にまとめる。--morton で空間順に変更できる。テンプレート再利用は未実装。
- `--clustered` は非対応時に失敗する。 `--prefer-clustered` は非対応時に従来経路を選ぶ。既定は従来経路。
- CLAS は RTX 4070 Ti で実行済み。PTLAS の初期構築と部分更新を実行済み。

## 再現手順

Windows x64、CMake、Ninja、C++17 コンパイラ、Windows SDK、`curl.exe`、`tar.exe` を使用する。
プレビュー機能の有効化には Windows の開発者モードが必要になる場合がある。
公式 NuGet パッケージを取得し、固定 SHA256 を照合する。ダウンロードと展開は無視対象の `build-agility/deps` に置く。

```powershell
.\tools\setup_agility.ps1
$sdk = (Resolve-Path build-agility/deps/sdk).Path
$dxc = (Resolve-Path build-agility/deps/dxc/build/native/bin/x64/dxc.exe).Path
cmake -S . -B build-agility -G Ninja -DCMAKE_BUILD_TYPE=Release "-DDXC_EXECUTABLE=$dxc" "-DRT_AGILITY_SDK_DIR=$sdk" "-DRT_DXC_PREVIEW_EXECUTABLE=$dxc"
cmake --build build-agility
ctest --test-dir build-agility --output-on-failure
.\build-agility\rt_dxr_caps.exe --require-dxr2
.\build-agility\rt_dxr_agility.exe scenes/cornell.rt out/cluster.pfm 256 42 8 --clustered
.\build-agility\rt_dxr_agility.exe scenes/cornell.rt out/prefer.pfm 256 42 8 --prefer-clustered
.\.venv\Scripts\python.exe tools/validate_agility.py
```

最後の検証は Cornell、鏡面・屈折、三角形を従来経路と選択経路で描画し、Mitsuba 3 の線形 RGB 参照と比較する。
結果は `out/agility_validation/report.json` に保存する。参照を省く場合は `--reference-spp 0` を指定する。
対応環境では画像差の許容値を `--max-relative-rmse` で変更できる。既定の 0.05 は回帰検出用の経験的な閾値。
複数 GPU では診断がいずれかの対応を検出しても、描画器が選ぶ最初の DXR 対応 GPU と一致しない場合がある。

任意の WARP 診断は `.\tools\setup_agility.ps1 -WithWarp` を実行し、CMake に
`-DRT_WARP_SDK_DIR=<build-agility/deps/warp の絶対パス>` を追加して再ビルドする。
`rt_dxr_caps.exe --warp` はローカル DLL を読み込んでデバイス作成を試す。WARP はこの診断専用で、描画器の実行先にはしていない。
SDK とコンパイラのバイナリは公開物に含めない。

## 旧ドライバーでの実測

Windows 11、RTX 4070 Ti、ドライバー 610.88 で app-local SDK 722 を読み込んだ。
実験機能の有効化と `OptionsRaytracing2` の問い合わせは成功し、DXR Tier は 1.2、`ClustersAndPTLASSupported` は 0 だった。
`--require-dxr2` は終了コード 3、`--clustered` は非対応エラーになった。
WARP preview 1.65535.22-preview のデバイス作成は `0x80070057` で失敗した。原因は未確定。

64×64、256 spp、深度 8、シード 42。Mitsuba 3.9.1 の scalar_rgb は 1024 spp、シード 19。
相対 RMSE は線形 RGB の RMSE を参照 RMS で割った値。

| シーン | フォールバックと従来の MSE | フォールバックと Mitsuba の相対 RMSE |
|---|---:|---:|
| Cornell | 0 | 0.02865 |
| 鏡面・屈折 | 0 | 0.03348 |
| 三角形 | 0 | 0.03243 |

GPU タイムスタンプは AS 構築と dispatch を別々に記録する。参照画像にも乱数による誤差がある。
この旧ドライバーでは CLAS を実行していないため、DXR 2.0 による時間短縮やメモリ削減は評価できない。
対応環境では複数回の実行と構築・描画・総時間の分離が必要になる。

## 621.47 での実測

RTX 4070 Ti、Agility SDK 722 で Options5 は Tier 1.2、OptionsRaytracing2 は ClustersAndPTLASSupported=1。従来 AS へのフォールバックを許さない --clustered の実行に成功。PTLAS の別試験は後述。上記 validate_agility.py で 64×64、深度 8、256 spp、Mitsuba 1024 spp の比較を再実行した。

|場面|CLAS と従来経路の MSE|CLAS と Mitsuba の相対 RMSE|
|---|---:|---:|
|Cornell|2.05e−17|2.86%|
|鏡面・屈折|6.41e−18|3.35%|
|三角形|8.33e−19|3.24%|

[3 シーンの記録](measurements/dxr621.json)。別に python tools/bench_clas.py で Cornell 64 spp、seed 801–809、順序を入れ替えて比較した。[9 組の GPU 時間](measurements/clas.json) の中央値は、従来 → CLAS で AS 構築 0.170 → 0.166 ms、描画 2.043 → 2.092 ms、各試行の合計 2.209 → 2.252 ms。合計が短いのは 7/9 だが中央値では増えた。1 クラスタだけの小場面で、安定した高速化は確認できない。ランタイムや CPU の準備・転送は含まない。両経路の画素最大絶対差は 1.91e−6。参照 2 枚は [経路予算の手順](direct-budget.md) で生成する。

## 仕様

- [Microsoft の Agility SDK 配布情報](https://devblogs.microsoft.com/directx/directx12agility/)
- [CLAS と PTLAS のプレビュー紹介](https://devblogs.microsoft.com/directx/clas-ptlas-preview/)
- [DXR Functional Spec Part 2](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing2.html)
- [HLSL のクラスタ形状仕様](https://microsoft.github.io/hlsl-specs/proposals/0045-clustered-geometry/)
- [Microsoft の Clustered Geometry サンプル](https://github.com/microsoft/DirectX-Graphics-Samples/tree/master/Samples/Desktop/D3D12Raytracing/src/D3D12RaytracingClusteredGeometry)

## 大規模 CLAS

RTX 4070 Ti、621.47、Agility SDK 722。Cornell の壁 5 面だけを均等分割し、光源と球はそのままにした。表面と放射分布が同じなので未分割の Mitsuba 4096 spp 参照 2 枚を共用。64×64、64 spp、深度 8、seed 801–807。各組で実行順をシャッフルした。時間は GPU タイムスタンプの中央値で、AS は BLAS と TLAS の構築を含む。合計は各試行で加算してから中央値を取った。CPU のジオメトリ準備・転送を含まない。

|三角形|クラスタ|AS ms 従来 → CLAS|描画 ms 従来 → CLAS|合計 ms 従来 → CLAS|
|---:|---:|---:|---:|---:|
|2562|31|.269 → .306|2.079 → 2.619|2.355 → 2.934|
|40962|488|.516 → 1.873|3.045 → 3.720|3.715 → 5.593|
|163842|1951|11.960 → 23.100|4.097 → 10.116|15.338 → 34.808|

最大規模の合計は従来 3.820–60.138 ms、CLAS 6.280–37.303 ms。先行ビルドでの同じ比較の中央値は 5.018 → 7.413 ms で、測定間の変動も大きい。全条件で中央値が増えたが、一定の倍率で遅くなるとは言えない。最大規模で CLAS 確保量 8241024 バイト、Cluster BLAS 323840 バイト。今回の実装は静的な平面を入力順でクラスタ化し、毎回全構築する。頂点共有、空間的な再配置、変形時の部分再利用の利益は測っていない。

全 21 組で従来との差は線形 RGB の RMSE で最大 6.33e−9。各規模・方式の独立参照補正 MSE は約 .004675。[全測定値](measurements/large-clas.json)。既存の独立参照 2 枚を用意して python tools/bench_large_clas.py で実行する。

## 動的シーンの PTLAS

[Microsoft の PTLAS 仕様](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing2.html) に沿って、静的な面と球群を別の BLAS・パーティションに置いた。初回は WRITE_INSTANCE で両方を書き込み、更新時は同じ PTLAS をソースと宛先にして、変換が変わった球群 1 件だけを書き込む。球の法線は物体空間のレイから求める。比較側は同じ BLAS を維持し TLAS を作り直す。各試行は初期構築と 1 回の更新、その後の描画。長期の更新劣化は未評価。

球群の x 移動量 −.125、.0625、.125、各 3 シード。GPU 256 spp、深度 8、64²。Mitsuba は各位置で球の座標を直接変更し 2048 spp。以下は 9 試行の中央値。初期は BLAS を含み、更新は最上位構造の処理とバリアのみ。描画時間の差から更新の利益を推定しない。

|方式|初期 ms|更新 µs|描画 ms|対 Mitsuba 相対 RMSE|
|---|---:|---:|---:|---:|
|TLAS 全再構築|.169|20.48|7.921|2.74%|
|PTLAS 部分更新|.224|75.78|7.400|2.74%|
|CLAS ＋ PTLAS|.217|77.82|7.090|2.74%|

PTLAS 単独は全再構築と 9 組すべて画素値一致。併用時の同じ比較は最大相対 RMSE 3.36e−9。今回の 2 インスタンスでは更新時間が約 3.7 倍になった。多数のインスタンスやパーティションに対する損益分岐点は未確定。

[全測定値](measurements/ptlas.json)。python tools/bench_ptlas.py で再現する。rt_dxr_agility に --move-spheres 0.125 を指定すると全再構築、--ptlas の追加で部分更新、さらに --clustered を追加すると CLAS 併用。いずれも対応機能がない場合は明示指定を失敗させる。

[空間順の比較・多数インスタンスの更新率別損益](spatial-sweep.md) も参照。
