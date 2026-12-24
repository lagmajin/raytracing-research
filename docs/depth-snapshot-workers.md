# 複数 worker の深度 MLMC

[共有 prefix](depth-snapshot.md)を専用の行並列 probe で評価した。各 worker は独立の統計を持ち、画素ごとの RNG を固定する。既存レンダラーの既定値は変更していない。

## 配分と測定

Windows x64、Core i5-13600KF、64²、深度 2 / 4 / 6、SAH・compact AVX2、power 光源選択。8 worker で 8 pilot seed、各深度 4 spp を測り、差分の標本分散と描画時間から整数配分を選んだ。予算は直接法 32 spp の推定費用。評価は別の 6 seed。Mitsuba 2048 spp × 2 の独立参照に対する補正 MSE。壁時間は 5 組の交互実行の中央値で、起動・シーン構築・保存・読込を含む。

|場面|配分 2 / 4−2 / 6−4|共有 MSE|直接 MSE|共有が勝った seed|
|---|---|---:|---:|---:|
|Cornell|42 / 5 / 2|.008252|.008754|5/6|
|rough|34 / 8 / 5|.012472|.011527|1/6|

|場面|worker|共有 ms|別追跡 ms|直接 ms|
|---|---:|---:|---:|---:|
|Cornell|1|112.65|109.99|155.66|
|Cornell|4|42.06|46.47|53.32|
|Cornell|8|35.08|39.05|45.47|
|rough|1|110.83|124.86|141.64|
|rough|4|38.88|47.95|48.56|
|rough|8|32.94|37.98|36.44|

全 worker で同じ seed の画像は完全一致。共有版と別追跡版も完全一致した。8 worker の描画時間中央値は Cornell 共有 / 別 / 直接で 16.41 / 18.90 / 24.37 ms、rough で 17.43 / 22.39 / 22.23 ms。小画像の起動費やスケジューリングの揺れが大きく、1 worker の Cornell では共有版が別追跡より遅かった。

pilot の 24 レンダーの壁時間合計は Cornell 900.6 ms、rough 493.7 ms。分散集計・参照作成は別途必要。8 worker の Cornell で直接法との差 10.39 ms が続くと仮定しても、pilot 回収には約 87 枚を要する。rough は画質が悪化しており、時間差だけで採用できない。

[全測定](measurements/depth-snapshot-workers.json)。Visual Studio x64 開発者 PowerShell で Release の `build-x64/rtcore.lib` を用意して実行する。

```powershell
./tools/build_depth_snapshot_workers.ps1
./.venv/Scripts/python.exe tools/bench_depth_snapshot_workers.py
```
