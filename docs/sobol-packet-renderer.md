# 経路 Sobol の AVX2 遅延生成

`--path-sobol-packet` は既存の経路 Sobol 整数値を 8 標本ずつ生成する。画素内の現在の 8 標本ブロックについて、要求された次元だけをキャッシュする。ブロックまたは scramble が変わると無効化する。キャッシュは worker ごとに確保し、画素ごとに有効ビットをリセットする。AVX2 と OS の保存領域対応を実行時に確認し、非対応時はスカラー経路を使う。既定設定は変更しない。

```powershell
./build-x64/rt_render.exe scenes/cornell.rt out/example.pfm 64 6201 6 --camera-sobol --path-sobol-packet
```

## 検証と時間

Release、Windows x64、Core i5-13600KF。Cornell、rough、many_lights、深度 6。各条件 3 回、スカラーと AVX2 の順をシャッフル。画像の PFM バイト列は全条件で一致した。CTest は全 9 件成功。表は描画時間中央値の AVX2/スカラー比で、1 未満が高速。

|場面|spp|worker 1|worker 4|
|---|---:|---:|---:|
|Cornell|1|1.083|1.084|
|Cornell|8|0.905|0.803|
|Cornell|64|0.850|0.841|
|rough|1|1.117|1.046|
|rough|8|0.814|1.121|
|rough|64|0.809|0.828|
|many_lights|1|1.043|0.919|
|many_lights|8|0.951|0.940|
|many_lights|64|0.927|0.877|

Cornell の 64 spp で select / first 次元モードは worker 1 で 0.974 / 0.913 倍。使用次元と追跡費により効果は変わる。時間には他プロセスの負荷による揺れがある。[全時間](measurements/sobol-packet-renderer.json)。

## 未使用レーン

`--sobol-packet-profile` は生成した次元ブロックと実際に参照したレーンを数える。計数の影響を避けるため時間比較では無効にした。Cornell の full では 1 spp に 58,290 ブロックを生成し、466,320 レーン中 58,290 を使用した。64 spp では 643,090 ブロック、5,144,720 レーン中 3,724,005 を使用した。8 レーンの一部だけを使う費用は 1 spp で特に大きい。各次元の厳密な時間を分離した測定ではない。[計数](measurements/sobol-packet-profile.json)。

既定版への影響は旧コミット `134221e` の Release と現版を交互に比較した。画像は一致。64 spp の時間比は多くが 1 付近で、Cornell の IID は 0.89 / 1.11 倍など揺れた。3 回の測定から小さな差の有無は確定できない。[比較記録](measurements/sobol-default-regression.json)。

## 再現

```powershell
ctest --test-dir build-x64 -C Release --output-on-failure
./.venv/Scripts/python.exe tools/bench_sobol_packet_renderer.py
./.venv/Scripts/python.exe tools/profile_sobol_packet.py
```

既定版比較には `134221e` のソースを別ディレクトリで Release ビルドし、`out/sobol-baseline-x64/rt_render.exe` に配置してから `tools/bench_sobol_default_regression.py` を実行する。比較ビルドは clang-cl、`--target=x86_64-pc-windows-msvc /EHsc`、Ninja、DXR 無効を使用した。
