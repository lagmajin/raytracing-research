# 深度 MLMC の共有 prefix スナップショット

[従来の深度差分](depth-mlmc.md)では 4−2 と 6−4 をそれぞれ二度追跡した。任意の `Options::depthSnapshots` に、深度 d で停止した場合の寄与を保存する。非発光ヒットではその頂点の直接光を加算する前の値を保存し、光源ヒットや経路終了時は残りの深度に最終値を入れる。呼び出し側は `maxDepth+1` 個の Vec を用意し、添字 1 以上を読む。

この API は表面輸送で terminal NEE と prefix sampling を使わない場合に限定する。通常のレンダラーでは無効。異なる深度の差分内で同じ経路を共有し、各 MLMC レベル間には独立した乱数を使う。

## 検証

専用 probe は各画素の jitter と経路 RNG を固定し、深度 2 / 4 / 6 の独立停止 trace と値を比較する。検査は Cornell と rough で成功し、6 評価 seed でも共有版と別追跡版の PFM は完全一致した。CTest に Cornell の停止値検査を追加。

Windows x64、Release、単一 worker、64²、SAH・compact AVX2、power 光源選択。配分は既存実験の Cornell 60 / 5 / 1、rough 49 / 7 / 3 を固定。直接法は深度 6 の 32 spp。Mitsuba 2048 spp × 2 の独立参照との積から補正 MSE を評価した。壁時間は 7 組の交互実行の中央値で、プロセス起動、シーン構築、画像保存・読込を含む。

|場面|共有 MSE|別追跡 MSE|直接 MSE|共有 / 別追跡 / 直接 壁 ms|
|---|---:|---:|---:|---:|
|Cornell|.006574|.006574|.009289|137.12 / 149.19 / 179.63|
|rough|.010712|.010712|.010420|151.72 / 168.38 / 181.30|

共有版の描画時間は Cornell 115.09 ms、rough 129.81 ms。別追跡は 127.66 / 139.60 ms。配分を決めた先行実験の pilot 費用は表に含まない。rough では画質が直接法をわずかに下回った。単一スレッドの専用 probe の値であり、既存の複数 worker レンダラー全体の速度向上率は未測定。

[全測定](measurements/depth-snapshot.json)。Release ビルド後、次を実行する。

```powershell
cmake --build build-x64 --target rt_depth_snapshot_probe
ctest --test-dir build-x64 -C Release --output-on-failure
./.venv/Scripts/python.exe tools/bench_depth_snapshot.py
```
