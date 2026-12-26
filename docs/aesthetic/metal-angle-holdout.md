# 金属照明角のホールドアウト追試と同時間 spp 比較

## 目的

前回の studio 金属パイロットで得た「キー面を20°傾ける」という候補を固定し、新しい `experiments/aesthetic/scenes/metal_eval.rt` で追試した。eval scene は異なるカメラ、背景、金属対象を持ち、角度や ROI を選ぶ調整に使っていない。さらに、同じ程度の時間を使う 2×64 spp と 1×128 spp を比べた。

この追試は既定レンダラーや材質を変えない。物理照明ではキーQuadだけを傾け、中心・面積・emission RGBを保つ。表示トーンは両シーン全候補で EV 0 / `reinhard-luminance`。

## 再現と検証

```powershell
.venv/Scripts/python.exe experiments/aesthetic/run_metal_holdout.py
.venv/Scripts/python.exe -m unittest experiments.aesthetic.test_metal_holdout -v
```

出力 `results/aesthetic/metal-angle-holdout-pilot/` に14本の派生scene/PFM、代表PNG、contact sheet、JSONを保存する。条件は160×100、depth 6、64/128/256 spp、seed `20261240`–`20261243`。64 spp のseed 40/41は base と angle で対にし、独立ノイズ評価に使う。seed42は128 spp、seed43は256 spp base reference。256 spp画像は比較器であって真値ではない。非空の出力先を上書きしない。

Metal ROIは手指定矩形。studio `[0.51,0.08,0.68,0.31]`、holdout `[0.39,0.18,0.62,0.57]`。rendererの材質IDを使った segmentation ではなく、対象球の周囲も含むscreen-space領域。

## 光源角の再現性

| シーン | キー面積 | emission RGB | ROI 平均輝度 base (64 spp平均) | ROI 平均輝度 angle (64 spp平均) | 対応差 angle−base |
| --- | ---: | --- | ---: | ---: | ---: |
| tuning studio | 7.00 | (21, 17, 12) | 0.17038 | 0.15648 | -0.01390 |
| holdout metal | 6.24 | (18, 15, 12) | 0.07216 | 0.07162 | -0.00054 |

対になる64 spp同一seed画像のmetal ROI RMSEは studio 0.03254、holdout 0.00766。baseのseed間RMSEはそれぞれ 0.03966 / 0.03142 で、照明差 / base noise の比は studio 0.82、holdout 0.24。独立seed追加後も、studio差はノイズ床以下、未見holdoutではさらに小さく、20°条件の効果は再現されなかった。物理的な向きは変わったが、対象に見える差をこのROIとサンプル数で安定して識別できない。

ROI白飛び率は studio 64 sppのbaseが約14.98–15.46%、angleが約14.98–15.30%。holdoutはbase約2.49–2.63%、angle約2.22–2.63%。128 spp同一seedでは studio 16.26% / 15.62%、holdout 2.63% / 2.56%。画面全体の白飛び率はJSONに保存する。クリップ率の差も角度効果の確証とは扱わない。

## 同時間の spp 対照

baseの64 sppを独立seedで2回レンダーして線形PFMを平均した結果と、128 sppを1回レンダーした結果を、それぞれ256 spp別seed画像と比較。64×2と128×1のwall timeは近かった。

| シーン | 2×64 wall | 1×128 wall | 64単発→256 RMSE | 64×2平均→256 RMSE | 128単発→256 RMSE |
| --- | ---: | ---: | ---: | ---: | ---: |
| studio | 6.35 s | 6.34 s | 0.03059 | 0.02281 | 0.02295 |
| holdout | 2.86 s | 2.91 s | 0.02412 | 0.01806 | 0.01657 |

studioでは同時間の64×2平均と128単発はほぼ同じ。holdoutでは128単発のRMSEが64×2平均より約8%低い。この差は小さい一標本比較で、256 spp側のノイズも残るため、高 spp の一般的優位を結論しない。

renderer wall timeはstudioが概ね64 spp 3.2秒/本、128 spp 6.3秒、256 spp 10.9秒。holdoutでは同じ順に1.4秒、2.9秒、5.3秒。合計14 renderの費用はこのCPUで約50秒。GPU測定や別機器との性能順位ではない。

## 限界と失敗条件

この未見sceneでは照明角差がノイズより小さかった。これは候補の材質、光源、camera、ROIの組合せに対する「効果を検出できない」結果で、反射角が無関係という意味ではない。ROIが物体輪郭ではないこと、金属specularに有限sppノイズがあること、平均とRMSEがハイライト形状・意図・材質らしさを要約しきれないことも限界。

前回の表示多尺度contrastは別の同一PFM処理であり、この追試の物理照明差へ混ぜていない。今回は追加の表示contrast条件を走らせていない。人間の評価・選好は未取得。
