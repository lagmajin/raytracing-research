# 表示段階の色相グレーディング比較

## 目的と入力

Issue #43 に沿い、同じ線形 HDR PFM から同じ EV 0 / `reinhard-luminance` 表示画像を作り、その後段だけで OKLab の色相を変えた。studio は調整用、屋外は評価用。評価側に合わせた係数変更はしていない。scene lighting や renderer material は変更せず、表示後のカラー変換だけを試した。

既定入力は `results/aesthetic/composition-mask-pilot-v6/` の studio / outdoor base PFM と被写体マスク。どちらも固定 128×80、24 spp の画像。保護判定は表示画像を OKLab へ変換して行う。neutral は chroma `<0.025`、保護する暖色帯は hue 25°–80° かつ chroma `>=0.06`。他の chromatic pixel だけを grade する。

## 再現

```powershell
.venv/Scripts/python.exe experiments/aesthetic/run_color_comparison.py
.venv/Scripts/python.exe -m unittest experiments.aesthetic.test_oklab_grading -v
```

候補は基準、hue +20°（類似色寄り）、hue +180°（補色寄り）、hue +180°かつ chroma ×1.35 の失敗診断。処理順は `linear PFM → 固定 tone map → OKLab → hue grade → linear sRGB → gamut clamp → sRGB encode`。`experiment.json` には変換値、保護率、30°刻み hue histogram、色差、gamut 指標、時間を記録する。PNG と contact sheet は `results/aesthetic/color-grading-pilot/` に保存し、空でない出力先は上書きしない。

## 結果

| Scene / grade | mean OKLab ΔE | p95 ΔE | neutral ΔE | protected warm ΔE | gamut外 pixel率 | subject mean ΔE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| studio 基準 | 0.00 | 0.00 | 0 | 0 | 0.00% | 0.00 |
| studio 類似色 +20° | 0.16 | 1.20 | 0 | 0 | 0.28% | 0.73 |
| studio 補色 +180° | 0.87 | 6.87 | 0 | 0 | 1.19% | 4.01 |
| studio 補色 + chroma ×1.35 | 1.00 | 7.98 | 0 | 0 | 1.81% | 4.63 |
| outdoor 基準 | 0.00 | 0.00 | 0 | 0 | 0.00% | 0.00 |
| outdoor 類似色 +20° | 0.69 | 1.79 | 0 | 0 | 0.05% | 0.65 |
| outdoor 補色 +180° | 3.96 | 10.50 | 0 | 0 | 0.67% | 3.72 |
| outdoor 補色 + chroma ×1.35 | 4.64 | 12.29 | 0 | 0 | 1.19% | 4.28 |

ΔE は量子化後表示色の OKLab ユークリッド距離 ×100。neutral/warm 保護マスク内の ΔE は両候補で 0.00。保護率は studio neutral 86.25%、暖色 2.72%、outdoor neutral 53.18%、暖色 0.55%。各候補の処理・PNG保存時間は基準で約1.5–1.6 ms、gradeで約5.3–5.8 msだった。小さな画像をこのCPUで処理した実測値。

## 失敗例と限界

補色回転に chroma ×1.35 を重ねると、sRGB 範囲外の pixel が studio 1.81%、outdoor 1.19% へ増える。実装は線形 sRGB を単純 clamp するため、その画素では色相と彩度が意図した OKLab 回転からずれる。contact sheet では屋外の青系主題と背景が橙・紫系へ強く寄る。これは範囲外を抑える gamut mapping ではなく、明確な失敗診断。

保護色は hue/chroma 閾値の二値マスクで、照明による色変化、近接した背景色、低彩度の重要色を誤分類しうる。neutral/warm の値を保護しても構図・階調・色の意図が保たれるとは限らない。hue histogram と ΔE、gamut率は色変化の記述量であって調和や好みの指標ではない。人間の選好は未測定。
