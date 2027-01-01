# 光輸送の高速化バックログ

## 可視性と時間適応の追加候補

0babcb7 の include/path_wave.inc と比較。S は検証順。1、2、4 は[両APIで部分検証](studio-visibility.md)、3 の拡張は未計測。

1. [VisCache](https://github.com/ManuelKugelmann/VisCache) の距離単調性。既存の同一区間再利用を拡張し、同じ始点、方向、時刻、tMin、マスクの不透明な影で、遮蔽ヒットより遠い終点と可視確認済み区間内の終点を検証。近傍セルや透過影には保証を拡張しない。
2. 同資料の Prediction-with-Correction。wfShadowHistory は追跡後の処理。追跡前の予測 v と独立な確率 p>0 の再追跡で v + I(V-v)/p を試す。負値のクリップ、履歴の衝突、分散×時間を検証。ライセンス未確認のためコード流用なし。
3. 可視性キャッシュによる光源選択は部分採用。既存の発光面ガイドには2ビットの遮蔽履歴がある。光源抽選への拡張では最低確率と逆PDF一致を検証。
4. [RTXPT](https://github.com/NVIDIA-RTX/RTXPT) の NEE-AT。静止時の画素別履歴と8×8タイル内の共有、遮蔽頻度を反映した混合分布を検証。光源変更後の追従、初回費用、時間相関は未検証。

### 後続の照合先

- A [GPU-Raytracer](https://github.com/jan-van-bergen/GPU-Raytracer) の Dynamic Fetch、Triangle Postponing、Spatial Split、80 B Wide BVH。ソフトウェア探索に限定して比較。
- A [pmndrs](https://github.com/pmndrs/pathtracer) と [RayTracing](https://github.com/AlexanderVeselov/RayTracing) の動的キュー補充、材質別ソート、Ray Query 共通化。既存の Wavefront と比較。Hash-based Owen Scrambling も別測定。
- A [NRD-Sample](https://github.com/NVIDIA-RTX/NRD-Sample) の確率的ローブ選択、PSR、History Confidence Retracing、L1/L2 放射輝度キャッシュ、SHARC。B は Stable Planes、Opacity Micromaps、Nested Dielectric Priority。

追加の探索語（採用状況未確認）

- Ray stream compression, persistent threads, packet frustum culling, ray termination prediction, warp aggregated atomics, work stealing, register pressure, shader specialization, payload compression, hit object optimization
- Adaptive light trees, portal sampling, spherical polygon sampling, product importance sampling, stochastic texture filtering, multiple scattering compensation, layered BSDF sampling, mixture guiding, regularization, control variates, zero-variance sampling
- Residual ratio, decomposition and spectral tracking, Dwivedi sampling, zero-variance random walk
- Quantized hit records, material deduplication, hot/cold split, indirect dispatch, GPU-driven work generation, work graphs, interval culling, visibility certificates, bounded error

[実装者の GitHub から追加した候補と採否条件](studio-engineer-candidates.md)

## 実装者別の検証順

下の既存一覧は残し、実装の順番を別に管理する。順位は人物の評価ではなく、このレンダラーでの対象頻度、削減できる処理、画質リスク、移植費用から決めた仮説。複数の未検証候補があれば上位から一つ試し、次は未着手の系統も一つ取り上げる。既存案を再試験する場合は先に前回と異なる仮説を書く。

|順|参照する実装・資料|現在地と次の比較|優先する理由と検証条件|
|---|---|---|---|
|1|[shocker / GfxExp](https://github.com/shocker-0x15/GfxExp)|[ReGIRと画面上の光源候補の部分再利用](direct-reservoir-budget.md)を実測。[Tungstenの立体角との併用](direct-solid-angle.md)も実測。[制限画素の追加標本と別seed検証](direct-retry.md)はVulkan Kitchenに限定採用|光源抽選・影の両方に効く可能性。全バウンスの評価回数、複数seedでの外れ値、履歴破棄時も測る|
|2|[tunabrain / Tungsten](https://github.com/tunabrain/tungsten/blob/88ea02044dbaf20472a8173b6752460b50c096d8/src/core/integrators/TraceBase.cpp#L417-L458)|[面光源の立体角と候補IDの再評価](direct-solid-angle.md)を両APIで試験。全灯の重みをセルで償却する案は未実装|小数灯では全灯の推定費が高い。2灯・多数灯で一様抽選と比較し、MISの競合PDFも合わせる|
|3|[diharaw / hybrid-rendering](https://github.com/diharaw/hybrid-rendering)|[移動影の再投影](shadow-local.md)を部分実験。次はインスタンスIDと動体の前変換を照合|低sppの品質に直結。物体移動とカメラ回転を分け、残像とMSEを併記|
|4|[Ingo Wald](https://github.com/ingowald)・下記S7|OptiX例の概要まで。細長い毛髪を方向付き境界でまとめる案は未検証|Kitchenで対象が乏しいためJunkshopで候補交差数とAS構築・VRAMを測る|
|5|[Yining Karl Li](https://blog.yiningkarlli.com/)|資料候補。未精読。媒質・入れ子の誘電体から既存処理と異なる手法を選ぶ|特殊光路は専用シーンを使い、薄い境界の欠落と透過率を先に検査|
|6|[Jacco Bikker / TinyBVH](https://github.com/jbikker/tinybvh)|[補助BVH8とキュー](shadow-local.md)実測済み。次はCPUの広幅BVHの構築と探索を分離|同じGPU補助判定の再調整は後回し。CPU側の葉アクセスと常駐バイトを別計測|

一巡後も下記の追加論文・未検証枠と照合し、該当しないシーンでの失敗を手法全体の不採用にしない。比較記録には対象API、ベースライン、品質、時間、メモリ、次に覆せる条件を残す。


順位・期待度・年は提案者の指定。年は書誌未照合。[ニューラル系15件](#ニューラル系の候補15件)を含む既存63件と追加のDXR 2.0候補9件。[追加論文35枠](#追加論文の比較枠)は再検証を含む。1〜63は[測定値](measurements/studio-backlog.json)を参照。部分実験を含み、各方式の完全実装を意味しない。
[9〜13](transport-cache-tests.md)・[14〜18](transport-visibility-tests.md)・[19〜27](transport-dxr-tests.md)・[28〜38](transport-vk-tests.md)・[39〜48](transport-studio-tests.md)・[49〜63](transport-neural-tests.md)の実験条件と採否。既存の部分実装を先に確認し、既存方式との差だけを測る。期待度は実測倍率を表さない。
[Junkshopの実験](junkshop-studio.md)に合わせ、DXRとVulkanで同一時間と同一画質の両方を比較する。

|順位|技術|期待度|削減対象|最初の検証|
|---|---|---|---|---|
|1|Area ReSTIR|S|被写界深度・AA|[境界判定を追試](junkshop-studio.md#候補の境界判定と継続履歴の圧縮)。単発では基準に届かず、時間再利用は未検証|
|2|EARS|S|無駄なバウンス|[履歴半減を追試](junkshop-studio.md#候補の境界判定と継続履歴の圧縮)。実験用、独立乱数の分散×時間は未検証|
|3|Lumen型Surface Cache|S|間接光・材質評価|[ワールド空間で追試](junkshop-studio.md#拡散面の記録と方向微分)。約31%再利用、誤差増加のため保留|
|4|Irradiance Gradients|S|拡散間接光|[方向微分を追試](junkshop-studio.md#拡散面の記録と方向微分)。約98.5%が通常追跡、既定無効|
|5|随伴重要度・Weight Window|S|寄与の小さい経路|[下側の重み窓を追試](junkshop-studio.md#光源木を使った継続経路の重み窓)。Vulkanで短縮、分裂と随伴方程式は未実装|
|6|ReSTIR PT Enhanced|A+|間接光の経路探索|[相互近傍を追試](junkshop-studio.md#相互近傍での再接続)。固定版より成功減、無効時より低速|
|7|Gradient-Domain PT|A+|必要サンプル数|[3方向の同一乱数と勾配復元](junkshop-studio.md#撮像位置をずらした勾配復元)。9 sppで改善、転送込みでは未採用|
|8|適応的な影レイ束の分割|A+|影レイ|[Vulkanの半分割を実測](projected-shadow-integration.md#隣接二隅からの半分割)。全画素一致、速度差不安定|
|9|Render Cache|A|動画・連続フレーム|DXR/Vulkanで平面距離を追試。履歴の過剰破棄に注意、実験用|
|10|SUBSPACE CULLING|A|BVH走査|CPUの三角形投影で交差約20%減、総時間悪化|

## 追加候補（提示順）

|技術|年|期待度|削減対象|最初の検証|
|---|---|---|---|---|
|Bounded VNDF Sampling|2024|S|無駄な反射レイ|[Junkshopで実験](junkshop-studio.md)。白色炉30条件再確認、既定化保留|
|BRDF Importance Sampling for Polygonal Lights|2021|S|面光源のサンプリング|CPU拡散面の16分割。近接・斜入射で有効、Cornellで悪化|
|Ratio Estimator|2018|S|ソフトシャドウ|CPU半影72条件、狭い可視域で偏り大、採用保留|
|Adaptive Quantization Visibility Caching|2013|A+|遮蔽判定|CPU実室で7 bitsでも光漏れあり。監査実験用|
|Z-Sampler|2020|A+|低sppのノイズ|CPU 4×4階層順序。低周波誤差を削減、画素MSEの改善は条件付き|
|Stratified Sampling of Projected Spherical Caps|2018|A|球形光源|投影スライスと逆CDF表を単体検証。球発光体の入力は非対応|
|Stochastic Transparency|2011|A|毛髪・半透明|Junkshop DXR/Vulkanで1層確定版を実測。髪のRMSE増、時間方向は未検証|
|Lightcuts|2005|B|多光源の集約|CPU確率的な枝の打切り。均一400灯で有効、強度差の大きい場合は保留|

## Agility SDK・DirectX 12 の追加候補

以下9件はDirectX 12向け。既存経路がある項目は適用範囲の拡大を検討する。
対応機能を実機で確認し、未対応時は現行経路を使う。期待度は提案者の指定。

|技術|期待度|改善対象|最初の検証|
|---|---|---|---|
|Work Graphs|S|レイのキュー管理・動的処理|影キュー常駐で約29%短縮、選択式。個別起動費未分離|
|Enhanced Barriers|S|GPU同期待ち|検証層警告解消。単独短縮は再現せず|
|WavePrefixCountBits|S|生存レイの圧縮|4列で実装。論理予約削減、短縮なし|
|WaveMatch|A+|同一材質・光源の集約|同一材質の定数共有、利益不安定|
|WaveMultiPrefix|A+|材質別キューの生成|材質列別の順位付け、画像一致、短縮なし|
|FP16演算の積極利用|A|レジスタ・帯域|毛髪LUTで微差、採用保留。スピル未測定|
|Cooperative Vector|A|ニューラルキャッシュ|previewで小型モデルの推論を実測。差なし。NRCは未検証|
|GPU Upload Heaps|B|CPU→GPU転送|ジオメトリ転送省略。起動改善なし、動的更新未検証|
|ExecuteIndirectの追加活用|B|空キュー処理の削減|全画面より短縮。全空では幅ゼロが優位、既定維持|

## Vulkan の追加候補

[NV拡張の検出記録](nri-vk-vendor-extension.md)に下記NV名9件を確認。
名前の列挙、個別機能・プロパティ、デバイス作成時の有効化、正常描画、性能採否を
別段階で管理する。先頭2件と共通キューは[Junkshopで実験済み](junkshop-studio.md)。28〜37の追試は[実測と制約](transport-vk-tests.md)を参照。非対応時は現行経路を維持。

|拡張|期待度|用途|最初の検証|
|---|---|---|---|
|[VK_NV_shader_subgroup_partitioned](https://docs.vulkan.org/refpages/latest/refpages/source/VK_NV_shader_subgroup_partitioned.html)|S|材質別のスレッド集約|Junkshopで両順序短縮、4材質単体は悪化。選択式維持|
|[VK_KHR_synchronization2](https://docs.vulkan.org/refpages/latest/refpages/source/vkCmdPipelineBarrier2.html)|S|同期の最適化|1.3で3条件を同期検証、画像一致、安定短縮なし|
|VK_NV_compute_occupancy_priority|A+|並行Compute処理の優先度|2キューで優先度の効果小、絞り込みで悪化。保留|
|VK_NV_cooperative_vector|A|ニューラル推論|フィルタ重み推論0.2304→0.2273 ms、改善小、保留|
|VK_NV_cooperative_matrix2|A|行列演算・キャッシュ推論|32×16×16で端数検証、0.2330→0.2340 ms、保留|
|VK_NV_cluster_acceleration_structure|A|複雑な形状の管理|JunkshopでAS要求量21.8%減、描画約22%悪化。実験専用|
|VK_NV_partitioned_acceleration_structure|A|動的シーン|5移動率×2配置で交差一致。TLAS更新に負け保留|
|VK_NV_shader_sm_builtins|A|SM単位の負荷分析|60 SMで3段別件数を測定。影のばらつき最大。診断用|
|VK_NV_shader_image_footprint|B+|テクスチャ読み込み管理|Junkshop UVで欠落0、境界で欠落。手動併用で試験内一致、保留|
|VK_NV_ray_tracing_motion_blur|B+|動画・モーションブラー|9時刻と画素別時刻で一致。全構築より有利、更新より遅く保留|

## 共通WavefrontキューのWave単位集約（1件）

[共有カウンタ](../include/path_wave.inc)へのレーン別加算をWaveごとに1回へ。
DXRはWaveActiveSumと[WavePrefixCountBits](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/waveprefixcountbytes)、
Vulkanは[投票と加算を実測](transport-vk-tests.md)。投票は通常版に届かず保留。材質別予約はWaveMatchと
WaveMultiPrefixの項目につなげる。影と継続の2種類の順位を独立に復元し、
Wave間の同期は残す。空・全生存・部分Wave・可変幅で重複や欠落がないか確認する。
64レーン全生存かつ幅32なら共有加算は理論上64→2回。DXRとVulkanの実時間は[Junkshop測定](junkshop-studio.md)参照。

## Junkshopの中小規模GPU最適化（新規10件）

先にDXILとSPIR-Vでロード、分岐、共通式、ループ展開を調べる。
最終的なレジスタ割当・スピル・メモリ取引は実機プロファイラで別に確認する。
中間表現での命令数だけを根拠に変更しない。

|候補|比較対象・破綻条件|
|---|---|
|毛髪交差定数の事前計算|[半径二乗を実験。長さは丸め差で撤回](junkshop-studio.md#毛髪定数と光源木と深度別特殊化)|
|Light Tree重複読込削減|[実装。DXILの静的bufferLoadを比較](junkshop-studio.md#毛髪定数と光源木と深度別特殊化)|
|光源上位ノード共有|[根の左右を実測](junkshop-studio.md#局所影キューの比較)。[幅優先と2・3段共有](transport-studio-tests.md)は画素一致、速度は保留。占有率と少数灯のGPU計測は未確認|
|レイ方向別分類|[影の4分類を実測](junkshop-studio.md#局所影キューの比較)。[二次の4方向と圧縮のみを比較](transport-studio-tests.md)。交差の安定短縮なし|
|光源別分類|[光源番号の下位2ビットを実測](junkshop-studio.md#局所影キューの比較)。[光源IDの4区間分類](transport-studio-tests.md)も短縮せず。全IDソート未検証|
|バウンス別シェーダー特殊化|[一次、中間、最終段を実装](junkshop-studio.md#毛髪定数と光源木と深度別特殊化)。[PSO作成を分離](transport-studio-tests.md)。初回費用増、常駐時の差も不安定|
|32/64/128スレッド比較|[影段を実測](junkshop-studio.md#局所影キューの比較)。[DXRローカルは32推奨、Vulkanは保留](transport-studio-tests.md)。端数一致、間接発行未検証|
|SoA/AoSoA|[32・64画素単位を比較](transport-studio-tests.md)。Vulkanは64が有望、DXRは保留|
|レジスタ生存期間短縮|[原点と重みの遅延読込](transport-studio-tests.md)。DXILピーク不変、実スピル未確認|
|投影立体角サンプリング|[地平線クリップと相対PDF](transport-studio-tests.md)。CPUの分散低下、GPUの時間増。選択式|

Bounded VNDF、Ratio Estimator、Z-Samplerは上の既存項目に統合。
DXR/Vulkan別に現行・単独・併用を交互に測る。FHD・12 spp・同じカメラを固定し、
線形RMSE、現像後の全体・前景・暗部誤差、GPU中央値・P95・P99・500 ms超過率、
VRAM、レイ数、交差・材質・影のGPU時間を記録する。計数と段階タイムスタンプは別走。
少数試行の上位百分位は最大値に退化するので長時間保証に使わない。

## ニューラル系の候補（15件）

Neural Adaptive Sampling と Neural Texture Compression は[Studio の試作・実測](junkshop-studio.md#学習による標本配分とテクスチャ圧縮)あり。両方とも既定では無効。

提示順。段階と期待度は提案時の評価。SDKの提供状況や当レンダラーでの採用を示すものではない。
[既存の学習実験](../experiments/renderer-performance/neural_probes.md)、
[デノイズ実験](../experiments/renderer-performance/neural_filter.md)、
[Studioの計測](junkshop-studio.md)を先に確認する。

|技術|用途|提案時の段階|期待度|次に比較する内容|
|---|---|---|---|---|
|Neural Denoising|ノイズ除去|実用済み|★★★★★|49 実測。単独は全体誤差減、髪・前景の勾配減で保留。OIDN は別転送|
|Neural Texture Compression|テクスチャ圧縮|SDKあり|★★★★★|50 実測。ガラス専用16ビットは角度誤差減、既存16ビットより遅く実験限定|
|Neural Radiance Caching|間接照明の計算省略|SDKあり|★★★★★|51 単発の画素別・ワールド定数・方向回帰と照明変更を比較。フレーム間の再収束は未検証|
|Neural Path Guiding|レイ方向の最適化|研究実装あり|★★★★★|52 DXRの分散×時間が通常比6.9%増。Vulkanも遅く保留|
|Neural Importance Sampling|重要な標本の選択|研究段階|★★★★★|53 DXRの有限候補再生で全4領域の分散増、見送り|
|Neural Control Variates|積分の分散削減|研究段階|★★★★★|54 独立標本の残差補正で分散増、見送り|
|Neural Materials|複雑な材質計算の近似|実装基盤あり|★★★★|55 CUDAのベイク近似は短縮するが未知UV・角度の誤差が大きく見送り|
|Neural Light Sampling|多数の光源から効率的に選択|研究段階|★★★★★|56 遮蔽なしの分散減。調光後の古いモデルは悪化、保留|
|Neural Adaptive Sampling|画素ごとの計算量配分|自前実装向き|★★★★★|57 同一予算の再生で早期大誤差増、既定採用見送り|
|Neural Preconditioning|連立方程式の高速化|研究段階|★★★★★|58 反復回数減。学習済み多項式に縮約可能、融合版比較は未検証|
|Neural Volume Rendering|煙・霧・炎の高速化|研究段階|★★★★|59 専用場の推論は短いが透過率誤差大、見送り|
|Neural SSS|表面下散乱の近似|研究段階|★★★★|60 平面の材質境界検査が有効。裏面・薄い部位は未検証|
|Neural BRDF|材質の反射関数の近似|研究段階|★★★★|61 相反性維持、斜入射ピークの誤差大で見送り|
|Neural Compression|シミュレーションキャッシュ圧縮|自前実装向き|★★★★|62 動く密度場の容量約75%減、復号遅延と誤差で見送り|
|Neural Scheduling|GPU処理方式の自動選択|自前実装向き|★★★★|63 中間負荷で既存の自動選択に対する追加効果なし、保留|

学習用シーンと評価用の視点・光源条件を分ける。学習・初期化を含む初回と常駐後を分け、
同一時間の線形HDR誤差、同一画質の総時間、追加VRAMを記録する。失敗した条件では既存方式に戻す。

## DXR 2.0 追加候補

[既存の実機記録](dxr2.md)と照合して進める。状態は提案時点の整理で、採用未確認は非対応を意味しない。機能ビット・SDK・ドライバー・対象GPUを記録し、従来BLAS/TLASとの構築、更新、探索、メモリ、交差結果の差を個別に測る。

|番号|機能|状態|優先度|次の比較|
|---|---|---|---|---|
|64|CLAS|実測済み|高|クラスタ粒度と探索時間|
|65|Cluster BLAS|実測済み|高|通常BLASとの更新込み比較|
|66|Cluster Templates|[Kitchen実測、描画悪化](kitchen-119.md)|非常に高い|反復形状での生成費と再利用回数|
|67|PTLAS|実験段階|高|更新率ごとの損益分岐|
|68|PTLASのパーティション単位移動|[全区画移動を選択採用](dxr-four.md)|高|個別インスタンス更新と一括移動|
|69|COMPRESSED1頂点圧縮|[混合精度を選択実装、画像差あり](dxr-mixed.md)|高|容量、交差誤差と継ぎ目|
|70|Clusterの移動・コンパクション|[密詰め移動を実測、既定見送り](dxr-four.md)|中|退避費、断片化と参照更新|
|71|GPU主導の加速構造生成|[CLAS引数生成を実測](kitchen-119.md)|非常に高い|CPU往復とGPU生成・同期の総時間|
|72|SM 6.10 TriangleObjectPositions|[頂点取得を実測、既定見送り](dxr-four.md)|高|頂点取得の帯域とシェーダー負荷|

## 追加論文の比較枠

提案の35枠を掲載。うち多角形光源は既存候補の再検証。FG+ は FG と同じ枠とする。優先度は提案値で、書誌・実装状況・報告倍率は着手時に確認する。S+ の Image-Space Russian Roulette はカメラレイ前の省略率、選別費、残差補正込みの分散×時間を別々に測る。SVGF は同じフィルタ半径とガイドで読み書き量、Residual Path Integrals は編集領域と遮蔽変化別に全再描画との差を測る。

|優先度|描画・再利用|検証対象|
|---|---|---|
|S+|[Image-Space Russian Roulette](https://cglab.gist.ac.kr/siga26isrr/)|画像空間の相関と不偏な省略|
|S+|[Optimizing SVGF for Modern GPU Architectures](https://jcgt.org/published/0015/01/02/)|メモリアクセス|
|S|[Selective Caching in Procedural Texture Graphs](https://diglib.eg.org/items/959136a7-5496-4392-9514-c54532cf7239)|部分キャッシュ|
|S|[Fast Procedural Noise by Monte Carlo Sampling](https://research.nvidia.com/labs/rtr/publication/fajardo2023noise/)|確率的ノイズ評価|
|S|[HyShare](https://pubmed.ncbi.nlm.nih.gov/41313714/)|標本とシェーディング共有|
|S+|[Residual Path Integrals for Re-rendering](https://arxiv.org/abs/2406.16302)|編集後の差分|
|S|[BRDF Importance Sampling for Polygonal Lights](https://momentsingraphics.de/Siggraph2021.html)|既存16分割との比較|
|S|[Revisiting Controlled Mixture Sampling](https://gfx.cs.uni-sb.de/publications/hua-2023-sig-cms.html)|制御変量と混合抽選|

|優先度|BVH・ジオメトリ|検証対象|
|---|---|---|
|S|[Memory-Efficient BVHs with Merged Nodes](https://graphics.cs.utah.edu/research/projects/bvh-merged-nodes/)|内部ノードと葉の統合|
|S|[Common Subtree Merging Compressed Opacity Micromaps](https://diglib.eg.org/items/1650488e-62ac-481c-9a27-bb2cdb7a48ce)|OMM可逆圧縮|
|S+|[Ray Tracing Massive Amounts of Animated Geometry](https://gpuopen.com/learn/ray-tracing-massive-amounts-animated-geometry/)|四面体ケージと変形|
|S|[Using Hardware Ray Transforms to Accelerate Ray/Primitive Intersections](https://diglib.cgv.tugraz.at/items/33d31012-9fd9-46fe-be25-bff4fbef087c)|方向付き境界箱|
|A|[RMIP](https://research.adobe.com/publication/rmip/)|変位面の逆写像|
|S|[Projective Displacement Mapping](https://arxiv.org/abs/2502.02011)|編集可能な凹凸|
|A|[Ray Tracing Animated Displaced Micro-Meshes](https://onlinelibrary.wiley.com/doi/10.1111/cgf.15225)|動的な微細形状|
|S|[Parameter-Preserving Real-Time BIM Rendering](https://tony7078.github.io/Parameter-preserving-Real-time-BIM-Rendering-via-Direct-GPU-Ray-Tracing/)|パラメトリック形状|

|優先度|光輸送・分散削減|検証対象|
|---|---|---|
|S|[ReSTIR FG](https://diglib.eg.org/items/df98f89d-a0ca-4800-9bc4-74528feaf872)・[Guided ReSTIR FG+](https://diglib.eg.org/items/f4bbd38a-fda9-4c43-afc9-dd31e3c5eec1)|フォトンの最終収集と既存PTとの差|
|S|[Spatial MIS for Real-Time Irradiance Probes](https://pubmed.ncbi.nlm.nih.gov/41774582/)|交差共有|
|A|[Proxy Tracing](https://arxiv.org/abs/2503.23412)|鏡面経路の置換|
|S|[ハッシュグリッドを用いた光源側経路リザーバ](https://www.ite.or.jp/ken/paper/20260302gAPG/)|部分経路の空間再利用|
|A|[Neural Resampling with Optimized Candidate Allocation](https://diglib.eg.org/server/api/core/bitstreams/453bbb95-6f11-4e2b-aeb2-7b3335e0fb2a/content)|候補予算|
|A|[Neural Product Importance Sampling via Warp Composition](https://doi.org/10.1145/3680528.3687566)|材質と光源の積|
|S|[Optimized and Aligned Anisotropic Monte Carlo Sampling Patterns](https://diglib.eg.org/items/3ba69a74-5071-4f8d-b98a-bdd53a6c42cc)|不連続境界への整列|
|A|[Cascaded Sobol’ Sampling](https://cascaded.projet.liris.cnrs.fr/paper.pdf)|既存Sobolとの高次元投影比較|

|優先度|デノイズ・媒質・CPU・特殊用途|検証対象|
|---|---|---|
|S|[Optimizing Vulkan Dispatch Schedules for Real-Time U-Net Denoising](https://publikationen.bibliothek.kit.edu/en/1000195383)|GPUスケジューリング|
|S|[Forget Superresolution, Sample Adaptively](https://balint.io/fssa/)|デノイズ込みの配分|
|S|[Denoising-Aware Adaptive Sampling](https://graphics.ucsd.edu/~henrik/papers/daas.pdf)|残差配分|
|S+|[Rendering Participating Media Using Path Graphs](https://arxiv.org/abs/2404.11894)|媒質の多重散乱再利用|
|S|[Efficient Monte Carlo Rendering of Implicit-Shaped Volumetric Emitters](https://www.sciopen.com/article/10.26599/CVM.2026.9450552)|SDF発光体|
|A|[A Control Variates Technique for Null-Collision Monte Carlo Algorithms](https://www.sciencedirect.com/science/article/abs/pii/S0022407326001949)|ヌル衝突制御変量|
|A|[Don't Splat Your Gaussians](https://arxiv.org/abs/2405.15425)|Gaussian散乱媒質|
|S|[Local Shading Coherence Extraction for SIMD-Efficient Path Tracing on CPUs](https://diglib.eg.org/items/c6718bf7-6857-4428-bd1f-024fc7e2edd8)|局所SIMD処理|
|未指定|[Efficient Metropolis Path Sampling for Material Editing and Re-rendering](https://diglib.eg.org/items/e6c5d981-18bf-4c9c-915f-7357cecf49c3)|材質編集|
|未指定|[Dynamic Scheduling for Data-Parallel Path Tracing of Large-Scale Instanced Scenes](https://pubmed.ncbi.nlm.nih.gov/41628046/)|分散負荷配分|
|未指定|[EventTracer](https://lagrangeli.github.io/EventTracer-simulator/)|camera-research向けイベントカメラ|

## GPU実行・フィルタリングの追加候補（6件）

優先度は提案値。以下は比較計画であり、今回の追加時点での高速化実績ではない。

|優先度|年・資料|既存経路との差分と次の比較|
|---|---|---|
|S|2024 [Filtering After Shading With Stochastic Texture Filtering](https://research.nvidia.com/publication/2024-05_filtering-after-shading-stochastic-texture-filtering)|#58 の[GPU試験](game/stochastic-texture-gpu.md)と[法線試験](game/stochastic-normal-render.md)を継続。色・粗さ・法線を同一標本で取得し、独立抽選と陰影後の多点参照に対する同時間MSEを比較。ボリュームは別試験。|
|S|2024 [A Fast GPU Schedule For À-Trous Wavelet-Based Denoisers](https://reinerdolp.com/paper/fast-svgf/)|既存の2026年SVGF候補と共通の入力で比較。段数、ガイド、境界処理を固定し、中間画像の転送量、共有メモリ、同期込みGPU時間、段別誤差を測る。|
|S|2026 [Exploring Execution Coherency in Hardware Ray Tracing Systems](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2026/EECS-2026-204.html)|[Kitchenの三角形専用経路](dxr-scratch.md)を基準に、通常のインライン追跡、明示キュー、SER対応経路を区別。二次レイの方向と材質の混在、バウンス別時間、再編成の費用を記録。|
|A|2025 [Stochastic Ray Tracing of 3D Transparent Gaussians](https://arxiv.org/abs/2504.06598)|透過Gaussianの専用シーンで重なり数を変え、整列合成参照との透過率誤差と分散×時間を比較。通常のガラス屈折とは別枠。|
|A|2025 [Real-time Discrete Visibility Fields for Ray-traced Dynamic Scenes](https://user.ceng.metu.edu.tr/~akyuz/files/realtime_dvf_cag.pdf)|移動球とタイル壁で可視性場の構築・更新費、古い遮蔽の残留、光漏れを測る。直接追跡への復帰条件も評価。|
|B|2020 [On Ray Reordering Techniques for Faster GPU Ray Tracing](https://doi.org/10.1145/3384382.3384534)|上記の実行コヒーレンス試験と共通化。未整列、方向別、空間別でキー生成・整列・書き戻し込みの時間とレイ数別の損益分岐を測る。|

動的試験は最終フレームだけでなく移動直前・直後も照合する。DXR と Vulkan は個別に採否を決め、適用対象外を区別する。

[実測への追記](dxr-coherence.md)　Sの3件とBのレイ並べ替えを常駐DXRで部分実装。共有メモリ版のフィルタをデノイズ指定時に採用。

## Local secondary ray ordering

[Resident comparisons](material-order.md) · [Ray papers](minor-ray-papers.md) · [Material papers](minor-material-papers.md)

[Cross-wave packets and five paper pilots](cross-order.md)

[Shadow majority, recent hit and four-basis glass measurements](srdh.md)
## 高優先度の追加検証 22件

検証の詳細は [時間方向のZサンプリングと初期試験](temporal-z.md)。優先度は検証順を表す。未検証の文献リンクは提案時のもの。

|順|候補|状態・次の判定条件|
|---|---|---|
|S1|[Z++](https://research.nvidia.com/labs/rtr/publication/ahmed2026zpp/)|Vulkanで時間方向のみ試験。非一様・3Dは未検証|
|S2|[Collaborative Texture Filtering](https://research.nvidia.com/labs/rtr/publication/akeninemoller2025collaborative/)|[DXR・Vulkanで2レーン共有を実測](packet-filter.md)。[Wave全体の共有](whole-wave.md)も実測。圧縮展開は未検証|
|S3|[Fast Procedural Noise](https://research.nvidia.com/labs/rtr/publication/fajardo2023noise/)|既存枠。CPUで高周波部分の抽選と非線形変換後の偏りを試験|
|S4|[Residual Path Integrals](https://www.iliyan.com/publications/ResidualPathIntegral/)|既存枠。変更領域外の反射と影も含む差分を検証予定|
|S5|[Practical Product Sampling](https://research.nvidia.com/publication/2020-07_practical-product-sampling-fitting-and-composing-warps)|CPUで1次元近似。遮蔽で分散が増える反例あり|
|S6|[Hierarchical Penumbra Casting](https://users.aalto.fi/~ailat1/publications/laine2005eurographics_paper.pdf)|[光源区画を階層判定](packet-filter.md)。Vulkanで[2枚の遮蔽物の区画和](whole-wave.md)も測定|
|S7|[Hardware Ray Transforms](https://diglib.eg.org/items/33d31012-9fd9-46fe-be25-bff4fbef087c)|既存枠。毛髪向けにインスタンス増加費用を含めて検証予定|
|S8|[NILE](https://research.nvidia.com/labs/rtr/publication/ahmed2026nile/)|[Vulkanで格子要素を実測](packet-filter.md)。[光源と最初のBSDFの4次元化](whole-wave.md)から[両APIの全バウンス](nile-transport.md)へ拡張。DXR tiledで選択|
|高01|[ART-Owen](https://arxiv.org/abs/2311.11664)|未検証。Sobolスクランブル費用|
|高02|[Hilbert Curve](https://arxiv.org/abs/2207.05415)|未検証。Z順との低周波誤差比較|
|高03|[Improved STF](https://arxiv.org/abs/2504.05562)|未検証。共有できないテクセルの補完|
|高04|[Online Path Sampling Control](https://arxiv.org/abs/2005.07547)|未検証。カメラ移動とキャッシュ失効|
|高05|[Charted MLT](https://arxiv.org/abs/1612.05395)|未検証。希少な鏡面経路|
|高06|[Neural Control Variates](https://research.nvidia.com/publication/2020-11_neural-control-variates)|既存54で分散増。相関を改善できる場合のみ再試験|
|高07|[Analytic Direct Illumination and Stochastic Shadows](https://eheitzresearch.wordpress.com/705-2/)|未検証。半影の残差分散|
|高08|[Product Path Guiding Using LTC](https://sdiolatz.info/publications/PPPG.html)|未検証。光沢と遮蔽の併用|
|高09|[Natural-Constraint Representation](https://lightrig.de/publications/p2014/HSLT/HSLT_preprint.pdf)|未検証。鏡面接続の成功率|
|高10|[Incremental BVH](https://dcgi.fel.cvut.cz/publications/2015/bittner-cag-bvh/)|未検証。移動量別の再構築との比較|
|高11|[Spatio-Temporal Architecture](https://dcgi.fel.cvut.cz/home/havran/ARTICLES/havran03egsr.pdf)|未検証。複数フレームのピークメモリ|
|高12|[RTX Beyond Ray Tracing](https://diglib.eg.org/items/71027ff2-ee5e-416c-b157-077a8391645d)|未検証。四面体媒質が必要|
|高13|[Once-More Scattered NEE](https://doi.org/10.1111/cgf.14583)|未検証。前方散乱の強い媒質|
|高14|[Projected Spherical Caps](https://www.iliyan.com/publications/ProjectedSphericalCaps/)|既存の単体試験あり。球発光シーンでの統合は未検証|

### 論文とGitHub実装を対にした次の検証

[常駐表示の実測](ray-studio-live.md#two-slot-native-display)では、Junkshop は先行描画だけで短縮できなかった。次の優先順は以下。どちらも仮説で、外部コードの移植や性能の追認はまだ行っていない。RTXPT と RTXDI は NVIDIA RTX SDKs License のため、ここでは公開設計資料のみ参照した。

1. [Execution Coherency](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2026/EECS-2026-204.html) と [RTXPT のパス分割](https://github.com/NVIDIA-RTX/RTXPT/blob/main/Docs/Design.md)。既存の全画面並べ替えと区別し、デルタ反射の継続を分けた場合だけを比較する。一次交差の再利用率、保存する状態のバイト数、再開時の追加コスト、総時間を測る。被写界深度で一次レイが異なる場合は再利用しない。
2. [ReSTIR GI](https://research.nvidia.com/publication/2021-06_restir-gi-path-resampling-real-time-path-tracing) と [RTXDI](https://github.com/NVIDIA-RTX/RTXDI)。既存の相互近傍再接続の失敗を踏まえ、拡散面だけの候補選別を先に比較する。再接続成功率、可視性レイ数、動体の残像、参照画像に対する線形誤差と総時間で判断する。

[実装と実測結果](path-study.md)　デルタ経路分離と、拡散経路の空間候補選択、追跡後の間接光リザーバーを両APIで比較。Junkshopの小幅な改善は選択式で残した。Kitchenでの誤差増加と履歴の追加メモリにより、既定での有効化は見送り。

## 実装者別の次候補

コード未移植・速度未測定。既存の広幅化、方向別ソート、法線摂動とは別に評価する。

1. [Jacco Bikker / TinyBVH](https://github.com/jbikker/tinybvh/blob/58439efd892f6738f7ffc4e7fcf3cd50ecb9a3b2/examples/tiny_bvh_optimizer.cpp#L527-L564) の構築後の部分木再挿入。MIT。CPUでBVH8化前に高コスト節を一巡し、構築費を回収するフレーム数と同距離ヒット差を測る。ドライバー管理の内部BVHは対象外。
2. [TinyBVH / mmmuscus の DOBB](https://github.com/jbikker/tinybvh/blob/58439efd892f6738f7ffc4e7fcf3cd50ecb9a3b2/examples/tiny_bvh_dobb_test.cpp)。MIT。細長い毛髪束で回転した子箱の候補削減と座標変換費を比較する。境界丸めで見逃しがないか確認。
3. [shocker / GfxExp TFDM](https://github.com/shocker-0x15/GfxExp/blob/b3303826086fe2ef3a606aabc5ebbec74443accd/tfdm/gpu_kernels/tfdm_preprocess_kernels.cu)。Apache-2.0、extは別条件。高さの上下限を持つMipで変位面の探索を絞る。実変位のある材質で三角形化とのVRAM、輪郭、影の差を測る。
4. [Yining Karl Li / Takua](https://blog.yiningkarlli.com/2019/05/nested-dielectrics.html) の媒質優先度管理。重なった容器と液体の偽界面処理を検証。記事のコードは転用せず独立実装を前提とする。

### Shadow BVH follow-up

- [Constrained leaf reinsertion and discrete frames](aux-frames.md) tested on three scenes.
- Ingo Wald / NVIDIA [cuBQL Rebin Morton](https://github.com/NVIDIA/cuBQL/blob/02890f880bf2dadbcd91c4950ff4da1998a79c52/cuBQL/builder/cuda/rebinMortonBuilder.h) (Apache-2.0). Re-encode only colliding Morton ranges in a local box, median split coincident centers. Measure collisions, scratch bytes and build cost with mixed scales.
- madmann91 [bvh v1 PLOC](https://github.com/madmann91/bvh/blob/2fd0db62022993963a7343669275647cb073e19a/include/bvh/locally_ordered_clustering_builder.hpp) (MIT). Merge mutually preferred neighbors by joint area in Morton order. Sweep search radii 4/8/16. See [fixed-capacity builder measurements](aux-builders.md) for the radius-eight experiment. Radii 4 and 16 remain open.

- [Embree pre-splitting](https://github.com/RenderKit/embree/blob/cee974a7c2b7d281c00165ecfc530f3dde4405e6/kernels/builders/primrefgen_presplit.h) (Apache-2.0). Reserve 0/4/8 duplicate references for high-waste triangles. Measure lost blocker coverage against fewer box passes.
- [bvh v2 MiniTreeBuilder](https://github.com/madmann91/bvh/blob/ad9f7ee3fa54014cef8e789a8d45a3c2e7a117d0/src/bvh/v2/mini_tree_builder.h) (MIT). Compare parallel grid-local trees and upper-level reconstruction on larger trees. [Longest-edge pre-split and scan fusion](aux-split.md) tested with 0 and 8 duplicate references. Grid splits remain open. See [parallel miniature subtrees and adaptive selection](aux-mini.md).

- [Embree BVH8 any-hit traversal](https://github.com/RenderKit/embree/blob/cee974a7c2b7d281c00165ecfc530f3dde4405e6/kernels/bvh/bvh_traverser1.h#L435-L465) (Apache-2.0). Compare CPU low-bit extraction alone and with next-candidate prefetch. GPU upper mask traversal already iterates set bits. See [CPU and GPU shadow study](main-parallel.md). Dense masks and early exits remain to be isolated.

- [bvh v2 parallel reinsertion](https://github.com/madmann91/bvh/blob/ad9f7ee3fa54014cef8e789a8d45a3c2e7a117d0/src/bvh/v2/reinsertion_optimizer.h#L237-L268) (MIT). Before BVH8 packing, propose moves for the top 1% and 5% of main-tree nodes by surface area. Reject conflicting moves and check depth limits, parent storage and amortization. Untested.
