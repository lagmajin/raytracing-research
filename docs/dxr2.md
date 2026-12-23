# DXR 2.0 と Agility SDK の検証

2026-12-23 時点で Microsoft のプレビュー仕様を対象にした検証。SDK 1.722.1-preview と DXC 1.10.2605.37-preview を固定する。
DXR 2.0 の CLAS と PTLAS は、SDK の導入に加えてアダプターとドライバーの機能公開が必要になる。

## 実装範囲

- `rt_dxr_caps` は app-local の D3D12Core を読み込み、実験機能の有効化、DXR Tier、`OptionsRaytracing2` を確認する。
- `rt_dxr_agility` は従来の BLAS/TLAS と、三角形から CLAS を作り Cluster BLAS にまとめる経路を持つ。球は従来の手続き的交差を使う。
- クラスタ経路は最大 42 面を入力順にまとめる。空間的なクラスタ最適化、テンプレート再利用、PTLAS は未実装。
- `--clustered` は非対応時に失敗する。 `--prefer-clustered` は非対応時に従来経路を選ぶ。既定は従来経路。
- CLAS は RTX 4070 Ti で実行済み。PTLAS は未実装。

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

RTX 4070 Ti、Agility SDK 722 で Options5 は Tier 1.2、OptionsRaytracing2 は ClustersAndPTLASSupported=1。従来 AS へのフォールバックを許さない --clustered の実行に成功。PTLAS の実行は未検証。上記 validate_agility.py で 64×64、深度 8、256 spp、Mitsuba 1024 spp の比較を再実行した。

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
