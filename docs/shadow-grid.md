# 補助BVH8による遮蔽判定と時空間フィルタ

[前回](mass-grid.md)と同じRTX 4070 Ti 621.47、MSVC Release、深度3、2 spp、常駐10フレーム。Kitchenは1920×1080静止。movedは青い板の一部をずらした512角の格子を固定し視点だけをX方向に1/64ずつ移動。物体の連続移動・AS更新は未試験。最初の2フレームを除いたGPUタイムスタンプの中央値を正逆2巡で平均、P95は16フレームから算出。ロード・CPU構築・転送・保存は含まない。最後の画像のみ同じAPIの32 spp参照と線形RGBで比較。乱数列が一部共通のため独立参照ではない。時間的なちらつき・残像の定量評価は未実施。MiBはローカルメモリの観測値。構築msは補助構造だけのCPU処理時間。

## 適用範囲

[TinyBVHのCWBVH変換](https://github.com/jbikker/tinybvh/blob/58439efd892f6738f7ffc4e7fcf3cd50ecb9a3b2/tiny_bvh_base.h)から、親の原点と軸別の2のべき乗の刻み、子の下限切り捨て・上限切り上げを採った。既存のハードウェアASは維持し、CPUで面積の大きな拡散面三角形64枚を抽出、重心の分布が広い軸で中央値分割し、3段ずつまとめた固定2階層のBVH8にする。CPU用の既存BVH8やTinyBVH全体をそのままGPUに載せたものではない。64枚未満またはopacity画像ありなら無効。非透過の試験用シーン限定。

float は子の境界値FP32、quant は8ビット。9ノードで1,728→648バイト（62.5%減）、三角形FP32とヘッダを含め4,036→2,956バイト（26.8%減）。VKは既存の4ワード刻みなので転送範囲はこの4倍。両APIとも固定の予約領域内であり、VRAM節約量とは異なる。カメラの最初のヒットから出る影レイに限定。葉の三角形内部に交差し、辺と区間端から離れた場合のみ遮蔽とする。ヒットしない場合や境界では通常探索。量子化で候補を見落としても通常探索に戻る。FP32交差の全ケースに対する数学的保証はない。

[専用の確認パス](measurements/shadow-audit.json)で10フレーム分の対象レイと陽性数を集計し、全陽性をハードウェアでも追跡。通常の測定では照合しない。

|条件|対象レイ|省略|誤遮蔽|
|---|---:|---:|---:|
|DXR Kitchen|13,427,055|3,450,487|0|
|VK Kitchen|13,436,557|3,451,594|0|
|DXR / VK 格子 各々|3,708,167|175|0|

## 影の時空間フィルタ

[diharawの再投影](https://github.com/diharaw/hybrid-rendering/blob/090360e0b231e6df38f0c0ce0b7465c8f8485b0e/src/shaders/shadows/shadows_denoise_reprojection.comp)と[空間フィルタ](https://github.com/diharaw/hybrid-rendering/blob/090360e0b231e6df38f0c0ce0b7465c8f8485b0e/src/shaders/shadows/shadows_denoise_atrous.comp)の考え方を影レイのカーネルに組み込んだ。filter は前フレームの2標本目の可視率を画素ごとに残し、次フレームで再投影位置と上下左右から深度・光源ID・法線の主軸と符号が合う履歴だけを重み付け。履歴がない場合は通常の影。可視率を近似するためバイアスがあり得る。32灯まで、静止または試験の横移動限定で、回転、一般の動きベクトル、複数段のà-trousは未対応。2面で8バイト/画素、1080pで15.82 MiB追加。

qfilter は圧縮版との併用。mom-filter は[shocker氏のSVGF](https://github.com/shocker-0x15/GfxExp/blob/b3303826086fe2ef3a606aabc5ebbec74443accd/svgf/gpu_kernels/svgf.cu)の分散推定も参考に局所一次・二次モーメントを評価。履歴長に3ビットを割り当て、可視率は8から5ビットに減らす。比較のplainは標準全画面キュー。

## 単独と併用

|条件|方式|ms|P95|MSE|MAE|MiB|構築ms|
|---|---|---:|---:|---:|---:|---:|---:|
|dx kitchen|plain|21.7539|22.9732|1.0861719|0.250973|980.90|0.000|
|dx kitchen|float|22.4617|24.5419|1.0861719|0.250973|980.90|13.507|
|dx kitchen|quant|22.2543|23.2822|1.0861719|0.250973|980.90|13.594|
|dx kitchen|filter|22.9545|24.2905|1.0798566|0.245766|996.75|0.000|
|dx kitchen|qfilter|22.4394|24.1505|1.0798566|0.245766|996.75|14.297|
|dx moved|plain|0.8635|1.4976|0.0551009|0.105562|107.15|0.000|
|dx moved|float|0.8325|1.0245|0.0551009|0.105562|107.65|0.334|
|dx moved|quant|0.8891|1.0696|0.0551009|0.105562|107.65|0.314|
|dx moved|filter|0.8338|1.5378|0.0540388|0.102569|109.19|0.000|
|dx moved|qfilter|1.0166|1.6387|0.0540388|0.102569|109.69|0.341|
|vk kitchen|plain|47.1187|51.5853|1.0785047|0.250539|651.61|0.000|
|vk kitchen|float|45.2353|49.0804|1.0785047|0.250539|651.61|14.145|
|vk kitchen|quant|48.3234|52.0767|1.0785047|0.250539|651.61|15.738|
|vk kitchen|filter|46.2650|50.4729|1.0721191|0.245300|670.23|0.000|
|vk kitchen|qfilter|45.7196|48.7648|1.0721191|0.245300|670.23|13.749|
|vk moved|plain|2.0547|4.3127|0.0551012|0.105563|128.86|0.000|
|vk moved|float|2.0653|4.9427|0.0551012|0.105563|128.86|0.340|
|vk moved|quant|2.4844|4.6783|0.0551012|0.105563|128.86|0.403|
|vk moved|filter|2.6020|4.4483|0.0540297|0.102547|133.67|0.000|
|vk moved|qfilter|2.6200|4.2810|0.0540297|0.102547|133.67|0.405|

## 再測定と局所モーメント

|条件|方式|ms|P95|MSE|MAE|MiB|構築ms|
|---|---|---:|---:|---:|---:|---:|---:|
|dx kitchen|plain|22.3529|24.4846|1.0861719|0.250973|980.90|0.000|
|dx kitchen|mom-filter|25.0383|28.1268|1.0810533|0.246812|996.75|0.000|
|dx kitchen|filter|23.0792|25.6481|1.0798566|0.245766|996.75|0.000|
|dx kitchen|quant|23.1399|24.6234|1.0861719|0.250973|980.90|16.487|
|dx moved|plain|0.7747|1.4676|0.0551009|0.105562|107.15|0.000|
|dx moved|mom-filter|0.8289|0.8512|0.0542717|0.103227|109.19|0.000|
|dx moved|filter|0.8317|2.3910|0.0540388|0.102569|109.19|0.000|
|dx moved|quant|0.8934|2.3890|0.0551009|0.105562|107.65|0.438|
|vk kitchen|plain|50.4368|59.4004|1.0785047|0.250539|651.61|0.000|
|vk kitchen|mom-filter|46.7068|54.4139|1.0733402|0.246362|670.23|0.000|
|vk kitchen|filter|47.1817|51.5794|1.0721191|0.245300|670.23|0.000|
|vk kitchen|quant|46.3571|61.6024|1.0785047|0.250539|651.61|13.287|
|vk moved|plain|2.0992|4.0159|0.0551012|0.105563|128.86|0.000|
|vk moved|mom-filter|2.5352|3.7036|0.0542675|0.103216|133.67|0.000|
|vk moved|filter|2.4391|3.7612|0.0540297|0.102547|133.67|0.000|
|vk moved|quant|2.0901|4.2340|0.0551012|0.105563|128.86|0.449|

## 前回採用した設定への追加

|条件|方式|ms|P95|MSE|MAE|MiB|構築ms|
|---|---|---:|---:|---:|---:|---:|---:|
|dx kitchen|previous|22.1593|23.3643|0.9125699|0.249691|980.90|-|
|dx kitchen|temporal-filter|22.3985|23.5596|0.9062424|0.244497|996.75|-|
|dx kitchen|float-previous|22.0613|23.4230|0.9125699|0.249691|980.90|-|
|dx moved|previous|0.7667|0.8182|0.0551009|0.105562|107.15|-|
|dx moved|temporal-filter|0.7555|1.3215|0.0540388|0.102569|109.19|-|
|vk kitchen|previous|47.8141|49.8400|0.9033232|0.249269|651.61|-|
|vk kitchen|temporal-filter|45.8717|49.6464|0.8969271|0.244042|670.23|-|
|vk kitchen|float-previous|45.2860|47.9048|0.9033232|0.249269|651.61|-|
|vk moved|previous|2.3603|3.9627|0.0533948|0.103600|128.86|-|
|vk moved|temporal-filter|2.3376|4.3428|0.0525736|0.101166|133.67|-|

## 判断と再現

previous はKitchenで重み付き履歴、移動時はDXRで通常、VKで面光源の順位付け。標本列が変わるため表をまたいでフィルタの効果を推定しない。

- VK Kitchen の実験プリセットは float-previous を選択。両巡とも短縮し平均で5.29%減、最終PFMのSHA一致。画質優先の temporal-filter は平均時間4.06%減、MSE約0.71%減、18.62 MiB増。2巡だけなので負荷変動を含み、他機種への一般化はしない。
- DXR Kitchen ではFP32の差は0.5%未満で逆順では悪化。移動時は両APIでフィルタのP95が悪化。これらは previous を維持する。圧縮は単独の初回で両APIとも遅く、モーメント追加も汎用採用を保留。通常のレンダラー既定値は変更しない。

前回と同じ実行ファイルとシーンを用意し、ルートから PowerShell で実行する。selected は同じ環境の integrated の結果と照合する。

~~~powershell
$p='experiments/renderer-performance/shadow_grid.py'
foreach($op in 'build','extra','build-audit','build-integrated','audit'){python $p $op}
foreach($a in 'dx','vk'){
    python $p $a
    python $p check $a
    python $p integrated $a
    foreach($s in 'kitchen','moved'){python $p selected $a $s}
}
python $p selected vk kitchen --quality
python $p report
python $p report -check
python $p report -integrated
~~~

生データは [DXR](measurements/shadow-dx-integrated.json) と [Vulkan](measurements/shadow-vk-integrated.json) ほか measurements/shadow-*.json。研究区切りで本体とsub1の最新更新Issueはそれぞれ #97 と #22。sub1 main は 654c8c08、未検討分の参照記録は進めていない。
