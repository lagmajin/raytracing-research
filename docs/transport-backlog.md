# 光輸送の高速化バックログ

順位・期待度・年は提案者の指定。年は書誌未照合。全件が追加検証待ち。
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
|Bounded VNDF Sampling|2024|S|無駄な反射レイ|従来VNDFとの有効方向率と粗さ別の積分誤差|
|BRDF Importance Sampling for Polygonal Lights|2021|S|面光源のサンプリング|斜入射時の分散とPDF評価費|
|Ratio Estimator|2018|S|ソフトシャドウ|分母が小さい半影でのバイアスと分散|
|Adaptive Quantization Visibility Caching|2013|A+|遮蔽判定|量子化別の誤判定率と更新費|
|Z-Sampler|2020|A+|低sppのノイズ|独立シード間の分散と空間相関|
|Stratified Sampling of Projected Spherical Caps|2018|A|球形光源|地平線をまたぐ光源の分散と標本生成費|
|Stochastic Transparency|2011|A|毛髪・半透明|多層毛髪の透過率と時間方向のちらつき|
|Lightcuts|2005|B|多光源の集約|既存Light Treeに対する選択費と最大誤差|
