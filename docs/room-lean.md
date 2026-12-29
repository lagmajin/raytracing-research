# VulkanのRT待ちとBLASの省メモリ構築

[前回のwarp 2048](room-ticket-stalls.md)を固定。BLASの PREFER_FAST_TRACE に LOW_MEMORY を追加する --room-lean を試す。TLAS、三角形順、材質、サンプリング、ワーカーは共通。構築ヒントなので内部ノード表現や分割法は指定しない。通常設定は変更しない。

## Nsight Graphics

Windows、RTX 4070 Ti、Vulkan Release、GPU Trace Profiler、Adaセット1、リアルタイムシェーダープロファイラ。各条件独立1トレースの[フレームカウンター](measurements/room-lean-profile.json)。RTは cycles_executed、結果待ちは long_scoreboard_pipe_rtcore、発行制約は mio_throttle_pipe_rtcore、L1待ちは long_scoreboard_pipe_l1tex、起動待ちはCSのレジスタ割り当て。すべて持続ピークに対する割合（%）。加算したり描画時間の内訳に換算したりできない。

|室内|構築|RT|結果待ち|発行制約|L1待ち|起動待ち|DRAM|
|---|---|---:|---:|---:|---:|---:|---:|
|Kitchen|通常|64.16|14.06|6.03|2.76|0.034|17.41|
|Kitchen|省メモリ|77.23|15.35|4.87|3.06|0.044|10.00|
|Bathroom|通常|76.68|12.56|3.07|3.81|0.045|18.82|
|Bathroom|省メモリ|78.54|11.51|2.23|4.01|0.049|20.43|

KitchenではRT結果待ちがL1待ちより大きく、レジスタによる新規ワープの起動待ちはわずか。省メモリ構築でDRAMのピーク比とRT発行制約は低下したが、RT実行と結果待ちのピーク比は増えた。探索が消えたとは言えない。ノード訪問数、レイ種別の内訳、前回の42 msの直接原因は取得できていない。省メモリ版は単体ELFが出ず、ネイティブ命令の比較はしていない。

## GPUタイムスタンプ

Nsightを外して[通常・省メモリ・省メモリ・通常](measurements/room-lean.json)の順に独立起動。静的な室内、横移動6位置、間接1回、3840×2160を2×2縮小するフルHD相当4 spp。各起動で12枚暖機後96枚を読み戻しなしに描画。GPUの平均msからfpsを算出。表示、縮小、転送、初期化、構築は除く。構築はGPUでのAS構築時間を別記。容量はBLASとTLASの要求量合計で、実際の総VRAM使用量ではない。

|室内|BLAS|要求量 B|構築2回 ms|描画平均 ms|fps|P95 ms|5 ms以内|
|---|---|---:|---|---:|---:|---:|---:|
|Kitchen|通常|100957312|4.99 / 12.46|6.0924|164.14|6.492|0/192|
|Kitchen|省メモリ|78036096|40.39 / 10.84|5.0663|197.38|7.153|123/192|
|Bathroom|通常|41405696|2.80 / 2.05|3.5854|278.91|4.045|192/192|
|Bathroom|省メモリ|32006272|2.22 / 1.57|3.1601|316.45|3.562|192/192|

Kitchenは要求量22.70%減、平均時間16.84%減、Bathroomは22.70%減、11.86%減。KitchenのP95は悪化し、構築も1回40 ms超。2起動だけで一般化できない。

## 画質の検査

起動ごとに経路を循環シフトし最終視点を読み戻した。通常は全6位置で既存の基準と縮小前HDRのSHA256が一致。省メモリ版は全位置で不一致。縮小後の線形RGBで各視点を等重みにし、各画素のいずれかのチャンネルが異なるものを集計。

|室内|差分画素数/2073600|MSE|最大絶対差|
|---|---:|---:|---:|
|Kitchen|313〜326|7.891e-8|0.827|
|Bathroom|4〜9|2.888e-6|4.848|

少数でも明るい点の差は無視できない。交差順や同距離のヒット選択の変化が考えられるが、最初に分岐した光路は未特定。通常の画質を要求する用途には採用せず、--warp-tickets --room-lean の実験に限定する。

## ワーカー数の追加比較

[省メモリ版の追試](measurements/room-lean-workers.json)は2048→4096→4096→2048で各96枚。[通常4096](measurements/room-tile-frames-warp-4096.json)は別途2起動。各構築設定の最終位置のみ同設定の2048と縮小前HDR一致。異なる起動の速度差には負荷変動も含まれる。

|室内|構築・グループ|平均ms|fps|P95 ms|5ms以内|
|---|---|---:|---:|---:|---:|
|Kitchen|省メモリ2048|5.3507|186.89|8.435|115/192|
|Kitchen|省メモリ4096|4.9835|200.66|5.379|121/192|
|Bathroom|省メモリ2048|3.2905|303.90|3.706|192/192|
|Bathroom|省メモリ4096|3.6651|272.84|4.284|191/192|
|Kitchen|通常4096|5.9382|168.40|6.533|0/192|
|Bathroom|通常4096|3.6840|271.44|4.181|192/192|

Kitchenの省メモリ4096は平均で200 fpsを超えたが、2起動別には5.046と4.921 msで、安定した達成ではない。Bathroomでも4096の一方は4.093 msまで悪化。自動切替は見送る。

[研究127](https://github.com/lagmajin/rendering-research-sub1/tree/731038d/experiments/rendering/127-randomized-audit)、proof 51、Issue 22の128予告を確認。抽選で見逃し件数を制限しても損失額は別問題。今回は短い系列で全時間と全6視点の差を確認し、無作為な監査による省略は使わない。作業先の最新Issueは#93。CPU、DXR、Mitsubaは再測定していない。

## 再現

build-hybrid-preview-vulkan で rt_projected_vk と rt_nri_vk_gbuffer_probe を Release ビルドし、ルートから実行。

```powershell
python experiments/renderer-performance/room_global_profile.py --lean
python experiments/renderer-performance/room_lean.py
python experiments/renderer-performance/room_lean_workers.py
python experiments/renderer-performance/room_tile_frames.py --mode warp --workers 4096
```
