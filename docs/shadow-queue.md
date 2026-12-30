# 補助BVH8用のキューと移動する影の履歴

[前回](shadow-region.md)と同条件。RTX 4070 Ti、621.47、MSVC Release、dxc cs_6_5、glslangValidator Vulkan 1.2。深度3、2 spp × 常駐10フレーム、キッチンは静止1920×1080、動的格子は512×512で遮光板のみ横移動。後者は影レイだけに見える解析形状で、TLAS更新や変形メッシュ、カメラ移動は含まない。参照は同じAPIの最終位置32 spp。線形RGBの最終画像で比較し、標本は一部共通。

## 実装

native は通常、short は探索打ち切り、region は成功率25%以上の領域に限定する従来方式。queue は同じ領域判定を材質評価の末尾に移す。最初の標本は全域で集計し、以降は一次ヒットからの影レイを作る時点で対象を分類。既存の二方向の予約処理を使い、グループ内で二種類の本数をまとめ、対象のレイIDを先頭から、通常のレイIDを末尾から書く。影カーネルは前半の対象キューだけで補助探索を行い、未確定の場合と後半は通常探索する。専用の論理キューを同一ディスパッチで消費するため追加のフル画面領域やCPU読み戻しはない。カウンタは補助木の前の予約領域を使い、通常のグローバルキューの単一バッチ128 spp以下限定。初回集計・補助木の制約は前回と同じ。

[shocker氏のReSTIR DIにおける可視性の再利用と再評価](https://github.com/shocker-0x15/GfxExp/blob/b3303826086fe2ef3a606aabc5ebbec74443accd/restir_di/gpu_kernels/optix_restir_di_rearch_kernels.cu#L81-L112)を確認。今回は可視性の扱いを参考に、前回の動き補償 flow に対して次を試した。ReSTIR DI全体の移植ではなく、いずれもバイアスを持ち得る影の近似。

- confidence は現在の板で遮蔽が確定した標本を黒のまま返す。過去の輝度の混入を防ぐ一方、その標本で履歴を更新しない。
- support は通常の5点の重み合計に対して履歴係数の上限を0.74に上げ、移動補償した2点では0.40に下げる。可視率の分散による減衰も調整。同じ光源でも面上の標本は変わるため、履歴と現在の可視性は必ずしも一致しない。

## 正逆2巡の結果

最初の2フレームを除くGPU中央値の平均、P95は16点。時刻はms、メモリはローカル観測値MiB。構築・シェーダーコンパイル・保存は除外。SHAは同じAPIの通常探索と比較。初回集計を含む10フレーム各方式の最終ログは [別表](measurements/queue-inclusive.json) に標本時間を記録。選択方式の再描画を含むため正逆ペアと区別する。

|API・シーン|方式|ms|P95|MSE|MAE|MiB|SHA一致|
|---|---|---:|---:|---:|---:|---:|---|
|dx dynamic|native|0.7980|1.5567|0.0555493|0.103378|107.15|True|
|dx dynamic|short|0.8113|1.9016|0.0555493|0.103378|107.15|True|
|dx dynamic|region|0.7944|1.7984|0.0555493|0.103378|107.15|True|
|dx dynamic|queue|0.7974|1.6056|0.0555493|0.103378|107.15|True|
|dx dynamic|flow|0.8643|1.4141|0.0544130|0.100323|109.19|False|
|dx dynamic|confidence|0.8381|1.4257|0.0548388|0.101539|109.19|False|
|vk dynamic|native|2.1135|3.5732|0.0555493|0.103377|128.86|True|
|vk dynamic|short|2.6207|4.8943|0.0555493|0.103377|128.86|True|
|vk dynamic|region|2.3257|6.6256|0.0555493|0.103377|128.86|True|
|vk dynamic|queue|2.4514|5.9171|0.0555493|0.103377|128.86|True|
|vk dynamic|flow|2.5542|3.6460|0.0544017|0.100294|133.67|False|
|vk dynamic|confidence|2.3377|4.1282|0.0548310|0.101520|133.67|False|
|dx kitchen|native|21.5309|22.7866|0.9125699|0.249691|980.90|True|
|dx kitchen|short|20.9991|21.4536|0.9125699|0.249691|980.90|True|
|dx kitchen|region|21.8739|24.6967|0.9125699|0.249691|980.90|True|
|dx kitchen|queue|21.9513|23.7795|0.9125699|0.249691|980.90|True|
|vk kitchen|native|43.5119|46.5886|0.9033232|0.249269|651.61|True|
|vk kitchen|short|44.8320|46.3956|0.9033232|0.249269|651.61|True|
|vk kitchen|region|44.0947|47.6579|0.9033232|0.249269|651.61|True|
|vk kitchen|queue|43.5207|46.1999|0.9033232|0.249269|651.61|True|

## 履歴重みの再試験（別の正逆2巡）

|API・シーン|方式|ms|P95|MSE|MAE|MiB|SHA一致|
|---|---|---:|---:|---:|---:|---:|---|
|dx dynamic|native|0.7570|0.9951|0.0555493|0.103378|107.15|True|
|dx dynamic|flow|0.7836|1.1981|0.0544130|0.100323|109.19|False|
|dx dynamic|support|0.8394|1.4021|0.0540577|0.099337|109.19|False|
|vk dynamic|native|2.2534|3.8554|0.0555493|0.103377|128.86|True|
|vk dynamic|flow|2.4635|4.7868|0.0544017|0.100294|133.67|False|
|vk dynamic|support|2.4004|3.5624|0.0540439|0.099302|133.67|False|

[DXR](measurements/queue-dx-change.json)・[VK](measurements/queue-vk-change.json)で前回と同じ変化領域1293画素を計測。前位置方向の射影係数は履歴なしで約0.096。残像そのものの割合ではない。

|方式|DXR 局所MSE / 射影|VK 局所MSE / 射影|
|---|---|---|
|flow|0.047996 / 0.10566|0.047969 / 0.10600|
|confidence|0.048457 / 0.09734|0.048453 / 0.09727|
|support|0.047715 / 0.11091|0.047687 / 0.11147|

## 判断

- [診断パス](measurements/queue-audit.json)の対象数、補助試行数、陽性数は前回と両API・両シーンで一致。初回込みでDXR Kitchenは13,427,055本中2,472,396本を試し1,359,890本で遮蔽。動的格子では両APIとも185,690本の試行が全て外れた。全標本の数学的一致は未証明。
- 通常探索に対して正逆とも速く中央値平均が2%以上短縮、P95悪化なし、最終画像一致の基準でDXR Kitchenだけshort。残りはnative。queueはVK Kitchenでregionより1.30%短いがnativeとほぼ同じで不採用。初回込み単一ログではDXR Kitchenのqueueは21.05 ms、nativeは21.58 msと逆転し、負荷変動に注意が必要。
- 動体用に履歴方式の中で射影係数優先ならconfidence、局所MSE優先ならsupportを実験ドライバで選択。どちらも他方の指標が悪化し、速度優先の既定にはしない。VKのsupportはflowより両巡で短縮したがDXRでは中央値平均が増加。一般シーンへの自動適用はしない。
- 研究開始・終了時の本体・sub1の更新順先頭は #97・#22、sub1 main 654c8c08 と GfxExp b3303826 は変化なし。

## 再現

前回と同じ実行ファイルとシーンを用意。生データは measurements/queue-*.json。

~~~powershell
$p='experiments/renderer-performance/shadow_region.py'
foreach($op in 'build','build-audit','build-support','bench','inclusive','region','audit','support','report'){python $p $op --queue}
python $p selected dx kitchen --queue
python $p quality vk mse --queue
python $p quality dx lag --queue
~~~
