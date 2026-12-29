# 光輸送の高速化バックログ

順位・期待度・年は提案者の指定。年は書誌未照合。全48件。Area ReSTIRとEARSは[部分実装の結果](junkshop-studio.md)を参照。
既存の部分実装を先に確認し、既存方式との差だけを測る。期待度は実測倍率を表さない。
[Junkshopの実験](junkshop-studio.md)に合わせ、DXRとVulkanで同一時間と同一画質の両方を比較する。

|順位|技術|期待度|削減対象|最初の検証|
|---|---|---|---|---|
|1|Area ReSTIR|S|被写界深度・AA|前景と背景の境界でレンズ・画素候補の再評価費と残像|
|2|EARS|S|無駄なバウンス|深度別の継続確率と分散×時間|
|3|Lumen型Surface Cache|S|間接光・材質評価|更新込みのヒット率と光漏れ|
|4|Irradiance Gradients|S|拡散間接光|接触部の補間誤差と再追跡率|
|5|随伴重要度・Weight Window|S|寄与の小さい経路|分岐数と希少な高輝度経路の誤差|
|6|ReSTIR PT Enhanced|A+|間接光の経路探索|既存の再接続に対する成功数と追加探索費|
|7|Gradient-Domain PT|A+|必要サンプル数|再構成込みの時間と境界誤差|
|8|適応的な影レイ束の分割|A+|影レイ|半影の分割費と省略数|
|9|Render Cache|A|動画・連続フレーム|移動時の遮蔽解除と履歴破棄率|
|10|SUBSPACE CULLING|A|BVH走査|既存の占有マスクとノード訪問数を比較|

## 追加候補（提示順）

|技術|年|期待度|削減対象|最初の検証|
|---|---|---|---|---|
|Bounded VNDF Sampling|2024|S|無駄な反射レイ|[Junkshopで実験](junkshop-studio.md)。等方GGXの有効方向率と白色炉誤差|
|BRDF Importance Sampling for Polygonal Lights|2021|S|面光源のサンプリング|斜入射時の分散とPDF評価費|
|Ratio Estimator|2018|S|ソフトシャドウ|分母が小さい半影でのバイアスと分散|
|Adaptive Quantization Visibility Caching|2013|A+|遮蔽判定|量子化別の誤判定率と更新費|
|Z-Sampler|2020|A+|低sppのノイズ|独立シード間の分散と空間相関|
|Stratified Sampling of Projected Spherical Caps|2018|A|球形光源|地平線をまたぐ光源の分散と標本生成費|
|Stochastic Transparency|2011|A|毛髪・半透明|多層毛髪の透過率と時間方向のちらつき|
|Lightcuts|2005|B|多光源の集約|既存Light Treeに対する選択費と最大誤差|

## Agility SDK・DirectX 12 の追加候補

以下9件はDirectX 12向け。既存経路がある項目は適用範囲の拡大を検討する。
対応機能を実機で確認し、未対応時は現行経路を使う。期待度は提案者の指定。

|技術|期待度|改善対象|最初の検証|
|---|---|---|---|
|Work Graphs|S|レイのキュー管理・動的処理|[影キューに実装](junkshop-studio.md)。ノード起動費・作業メモリを比較|
|Enhanced Barriers|S|GPU同期待ち|同じ依存関係でバリア前後のGPU時間と検証層の警告を比較|
|WavePrefixCountBits|S|生存レイの圧縮|pathtrace.hlslで使用済み。ローカルキューの予約回数と稼働率を比較|
|WaveMatch|A+|同一材質・光源の集約|材質混在率ごとの重複ロード数と時間|
|WaveMultiPrefix|A+|材質別キューの生成|材質別の予約回数、順序差と画質|
|FP16演算の積極利用|A|レジスタ・帯域|FP32とスピル、HDR誤差、オーバーフローを比較|
|Cooperative Vector|A|ニューラルキャッシュ|モデルを固定し推論時間と変換費を計測|
|GPU Upload Heaps|B|CPU→GPU転送|初回転送と常駐更新時のCPU待ち・VRAMを比較|
|ExecuteIndirectの追加活用|B|空キュー処理の削減|src/dxr.cppに既存呼び出しあり。空率別に引数生成込みで評価|

## Vulkan の追加候補

[NV拡張の検出記録](nri-vk-vendor-extension.md)に下記NV名9件を確認。
名前の列挙、個別機能・プロパティ、デバイス作成時の有効化、正常描画、性能採否を
別段階で管理する。先頭2件と共通キューは[Junkshopで実験済み](junkshop-studio.md)。その他は機能ビット以降未検証。非対応時は現行経路を維持。

|拡張|期待度|用途|最初の検証|
|---|---|---|---|
|[VK_NV_shader_subgroup_partitioned](https://docs.vulkan.org/refpages/latest/refpages/source/VK_NV_shader_subgroup_partitioned.html)|S|材質別のスレッド集約|優先。木材12、金属8、ガラス5、毛髪7の32レーンで同一材質ID内の不変データ読み出し数と集約費。SERと別に測る|
|[VK_KHR_synchronization2](https://docs.vulkan.org/refpages/latest/refpages/source/vkCmdPipelineBarrier2.html)|S|同期の最適化|1.3コア経路も確認。従来、Barrier2同範囲、実際の書込→読込に範囲限定の3条件で同期検証とGPU待ち時間を比較|
|VK_NV_compute_occupancy_priority|A+|並行Compute処理の優先度|並走時の重なりとP95|
|VK_NV_cooperative_vector|A|ニューラル推論|現行推論との変換込み時間と精度|
|VK_NV_cooperative_matrix2|A|行列演算・キャッシュ推論|タイル占有率、端数処理と時間|
|VK_NV_cluster_acceleration_structure|A|複雑な形状の管理|BLASとの構築費・メモリ・探索費|
|VK_NV_partitioned_acceleration_structure|A|動的シーン|移動率別の更新費と交差一致|
|VK_NV_shader_sm_builtins|A|SM単位の負荷分析|SM別仕事量の偏りと診断オーバーヘッド|
|VK_NV_shader_image_footprint|B+|テクスチャ読み込み管理|ページ要求数と欠落率|
|VK_NV_ray_tracing_motion_blur|B+|動画・モーションブラー|時刻別の交差と残像、構築費|

## 共通WavefrontキューのWave単位集約（1件）

[共有カウンタ](../include/path_wave.inc)へのレーン別加算をWaveごとに1回へ。
DXRはWaveActiveSumと[WavePrefixCountBits](https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/waveprefixcountbytes)、
VulkanはsubgroupBallotとsubgroupAddを比較する。材質別予約はWaveMatchと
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
|光源上位ノード共有|[根の左右を実測](junkshop-studio.md#局所影キューの比較)。上位1〜3段を共有メモリに配置。同期、占有率、小規模光源での逆転を確認|
|レイ方向別分類|[影の4分類を実測](junkshop-studio.md#局所影キューの比較)。二次レイの方向ビン別に探索時間と再配置費を比較|
|光源別分類|[光源番号の下位2ビットを実測](junkshop-studio.md#局所影キューの比較)。影レイの光源ID別に可視性とキュー再編成費を比較|
|バウンス別シェーダー特殊化|[一次、中間、最終段を実装](junkshop-studio.md#毛髪定数と光源木と深度別特殊化)。PSO生成時間の分離は未測定|
|32/64/128スレッド比較|[影段を実測](junkshop-studio.md#局所影キューの比較)。現行64画素のタイル、共有カウンタの桁数、端数レーンと間接引数を揃える|
|SoA/AoSoA|光路状態を項目別とWave幅単位で比較。変換費とVRAMも測定|
|レジスタ生存期間短縮|材質評価前後の一時値の生存区間を比較し、再計算とスピルの交換条件を測る|
|投影立体角サンプリング|面光源の斜入射・地平線交差で面積PDFと立体角PDFを照合し、MIS分散と時間を比較|

Bounded VNDF、Ratio Estimator、Z-Samplerは上の既存項目に統合。
DXR/Vulkan別に現行・単独・併用を交互に測る。FHD・12 spp・同じカメラを固定し、
線形RMSE、現像後の全体・前景・暗部誤差、GPU中央値・P95・P99・500 ms超過率、
VRAM、レイ数、交差・材質・影のGPU時間を記録する。計数と段階タイムスタンプは別走。
少数試行の上位百分位は最大値に退化するので長時間保証に使わない。
