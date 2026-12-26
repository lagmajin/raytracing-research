# 時間的な露出調整の合成連番パイロット

## 実験範囲

Issue #47 に沿って、固定 exposure、フレーム独立の幾何平均測光、時間正則化を短い連番で比較した。入力画像は既存の studio / outdoor 基準PFM（各128×80、24 spp）で、カメラ動作を含まない合成系列。studio を調整側、outdoor を評価側とし、最後に outdoor へハードカットする。

30 frames / 24 fps の入力は frame 0–5 が studio の基準光、6–17 が同じ線形画像を一様に4倍した急な光量変化、18–29 が outdoor の基準画像。PFMへの一様倍率は光源強度変化の合成近似で、再レンダーではない。cut は別シーンの PFM へ切り替える。露出以外の色調・構図変化制限や動き補償は対象外。

## 再現

```powershell
.venv/Scripts/python.exe experiments/aesthetic/run_temporal_exposure.py
.venv/Scripts/python.exe -m unittest experiments.aesthetic.test_temporal_exposure -v
```

既定の測光目標は線形輝度幾何平均 0.18。時間法は `alpha=0.35` の一次追従と、通常フレームで最大 0.25 EV/frame の変化制限を使う。cut 時は履歴を目標 EV へリセットする候補と、リセットしない診断候補を別に出す。出力先 `results/aesthetic/temporal-exposure-pilot-v2/` に全120 PNG、`contact-sheet.png`、frameごとのEV・輝度・クリップ値を含む JSON を保存する。入力PFM / mask、系列長、event frame、light scale、alpha、step cap、目標輝度はCLIで変更できる。空でない出力先は上書きしない。

## 結果

frame 6 の4倍光量段差は測光目標EVを +2.40 から +0.40 へ変える。frame 18 の cut は outdoor の目標を +3.43 EV にする。

| 方式 | EV総変動 | 最大EVステップ | 光量段差追従 | cut直後の目標誤差 | cut後追従 |
| --- | ---: | ---: | ---: | ---: | --- |
| 固定 EV 0 | 0.00 | 0.00 | 露出追従なし | -3.43 EV | なし |
| frame independent | 5.02 | 3.02 | 0 frame | 0.00 EV | 0 frame |
| 時間正則化 + cut reset | 4.95 | 2.98 | 9 frames | 0.00 EV | 0 frame |
| 時間正則化、resetなし | 4.74 | 0.25 | 9 frames | -2.73 EV | 12-frame区間内に±0.1 EVへ未到達 |

時間正則化は段差直後に古い露出値を残す。frame 6 は目標 +0.40 EV に対して +2.15 EV を適用し、subject white-clip proxy が frame 5 の 11.46% から 25.99% へ上がった。mean display luminance も 0.2132 から 0.4029 へ一時的に増えた。追従を滑らかにしても、適応遅れが強い光量変化で露出過多を作る失敗例である。

scene cut で履歴をリセットすると、cut先の目標EVにその場で一致した。リセットしない方式は -2.73 EV の誤差から始まり、12 frames 後も -0.20 EV だった。リセット候補の最大EV step が大きいのは、cut時に意図して履歴を破棄したため。

固定露出はEV軌跡が変わらないが、frame 5→6 の全体表示平均輝度が 0.0642→0.1786、cut frame 17→18 が 0.1786→0.0348 と変わる。frame independent は合成照明段差の輝度変化をほぼ相殺する一方、EVと色/階調の急変を許す。この条件では frame 5/6 の表示平均輝度がどちらも約0.2132で、主題白飛び率は約11.46%。自動露出の幾何平均目標が主題保護を保証しない。

4方式 x 30 frame の表示変換と PNG 保存はこの実行で各方式 0.09–0.16 秒。これは CPU 上の小さな 128×80 配列処理で、GPU測定や本番動画性能を表さない。

## 評価上の限界

時間変動指標は EV の総変動・最大ステップと、合成画像の frame mean / mask内輝度・クリップ率。動きのある実写、パン、オブジェクト遮蔽、実際の照明変化、時間方向のノイズ、視覚の時間積分は扱わない。cut間の画素差は異なる構図なのでちらつき測定に使わない。代理値から見た目の好みは推定できない。人間の選好は未評価。
