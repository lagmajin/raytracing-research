# GGX の方向サンプリングを変える3実験

C++ と HLSL で材質名の末尾を指定する。ggx:v は可視法線（VNDF）、ggx:mix は VNDF 75% と余弦25%、ggx:pick は実験用選択。末尾なしは余弦。補償版は ggxauto:v など。GPU は RTX 4070 Ti の DXR 1.1 inline。

[球冠を用いる方法](https://cdrdv2-public.intel.com/782052/sampling-visible-ggx-normals.pdf)で伸縮空間の可視法線を生成する。視線余弦 v、反射余弦 l、半角方向 h として上半球の密度は D(h)G₁(v)/(4v)。下半球は寄与ゼロで終了し再抽選しない。混合時の密度 p はこれと l/π の重み付き和。直接照明、影の上界、発光面ヒットの MIS で同じ p を使い、継続重みは f l/p。CTest は法線視の継続確率 1/(1+α²)、斜視を含む密度積分と標本の一次モーメント、混合密度を検査。

## 1 単一散乱と Mitsuba

scenes/ggx1.rt の2球の α を揃えた。64²、深さ8、64 spp。Mitsuba 3 scalar_rgb roughconductor 2048 spp seed 213。GPU seed 121–127、CPU 121–123。行34–51、列17–47の矩形で線形RGBの平均二乗誤差を集計。背景も含む。α=0.125 で GPU は余弦0.076114 → VNDF 0.005181、CPU は0.050832 → 0.005336。GPU dispatch 中央値は2.742 → 1.919 ms。α=0.875 は GPU で0.0001166 → 0.0001349 と悪化。参照自体にもノイズがある。

## 2 補償との複合

[実験19](https://github.com/lagmajin/rendering-research-sub1/tree/main/experiments/rendering/19-cost-mixture) の分散×費用の考え方を使用。画素ごとの seed 間不偏分散の領域平均 V と、順番をシャッフルした GPU dispatch 中央値 t の積を比較。表は Vt の余弦比。固定時間での誤差を推定する指標で、実際の速度倍率とは異なる。低ランク補償版の物理モデルは Mitsuba 単一散乱と異なるため画像 MSE を省いた。

|α|単一 VNDF|単一 混合|補償 VNDF|補償 混合|
|---|---:|---:|---:|---:|
|0.125|0.042|0.071|0.062|0.068|
|0.25|0.316|0.283|0.334|0.240|
|0.53|0.716|0.674|1.065|1.061|
|0.875|1.242|0.976|1.713|1.221|

## 3 未使用の粗さと seed 191–195

α<0.19 で VNDF、その先は単一なら0.60未満、補償なら0.39未満で混合、残りは余弦という仮説を固定。選択された方式を明示した場合と seed 191 の画像が一致。

|α|単一の選択と Vt 比|補償の選択と Vt 比|
|---|---|---|
|0.183|VNDF 0.275|VNDF 0.318|
|0.40|混合 0.757|余弦 1|
|0.71|余弦 1|余弦 1|

α=0.4 の補償では VNDF の領域 Vt 比が0.584で選択を外した。一方で全画面の V 比は1.024。α=0.183 単一は VNDF で領域 MSE 0.009501 → 0.002575、時間1.875 → 1.927 ms。時間の揺れが大きく、同一シーンでの検証に限る。既定設定は維持。

[研究依頼](https://github.com/lagmajin/rendering-research-sub1/issues/11) と [独立した白色炉検証](https://github.com/lagmajin/rendering-research-sub1/pull/12)。

## 再現

Release ビルド後に順番に実行。データは [調整用](measurements/proposal-train.json)、[CPU](measurements/proposal-cpu.json)、[検証用](measurements/proposal-test.json)。

~~~powershell
python tools/bench_proposals.py --refs
python tools/bench_proposals.py
python tools/bench_proposals.py --cpu
python tools/bench_proposals.py --holdout
~~~
