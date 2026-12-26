# 撮影スタイル設定の保存・再読込パイロット

## 目的

Issue #48 の提案から、high-key、low-key、backlight を独立した JSON 設定として保存し、再読込後にスタジオ調整シーンと未見の金属シーンへ適用する小規模実験を行った。各プリセットは露出、照明、カメラを別の項目に持つ。露出だけ、または照明だけを基準値へ戻した派生も描画し、効果を分けて観察する。プリセット適用は opt-in の実験スクリプト内だけで行う。

## 再現

```powershell
python -m unittest experiments.aesthetic.test_cinematography_presets
python experiments/aesthetic/run_cinematography_presets.py --renderer build/rt_render.exe --width 128 --spp 32 --seed 20261248 --depth 6 --output results/aesthetic/cinematography-presets-pilot-v2
```

評価用シーン `experiments/aesthetic/scenes/metal_eval.rt` はプリセット調整には使っていない。出力は `results/aesthetic/cinematography-presets-pilot-v2/` の `experiment.json`、シーン、PFM、表示 PNG、設定 JSON に保存される。スクリプトは空でない出力先を拒否する。既存の初回出力先に対して再実行し、拒否され既存ファイルを保護することを確認した。PFM は固定の `reinhard-luminance` で表示変換し、露出 EV は表示変換の前に `2^EV` 倍する。左右並べ替えはないため、これは人間の盲検選好試験ではない。

## 設定と独立解除

| 設定 | 表示露出 | key 強度 | fill 強度 | key 傾き | FOV 差 |
|---|---:|---:|---:|---:|---:|
| high-key | +0.35 EV | 1.15× | 1.80× | 0° | 0° |
| low-key | −0.45 EV | 0.70× | 0.22× | 0° | 0° |
| backlight | 0 EV | 1.20× | 0.16× | 35° | 0° |

プリセット JSON は `experiments/aesthetic/presets/` にある。各シーン・各モードの設定を保存してから再読込し、同じ入力に二度適用した派生 `.rt` の SHA-256、露出、適用済み成分が一致することを確認した。20/20 組で一致した。`reset_exposure` は露出のみを0 EVへ、`reset_lighting` は key/fill 強度と傾きを基準へ戻す。もう一方の系統とカメラ設定は保持する。テストは JSON の往復、露出解除後の照明維持、照明解除後の露出維持を確認する。

## 条件と実測

- CPU 実行ファイル: `build/rt_render.exe`。画像サイズ 128×80、32 spp、seed 20261248、depth 6。
- 合計20レンダー。描画時間は tuning で0.95–1.21秒/枚（平均1.11秒）、evaluation で0.51–0.63秒/枚（平均0.58秒）。計測はスクリプトの `perf_counter` でプロセス起動を含む。表示変換と PNG 保存時間は JSON に個別記録。
- 指標は表示後の sRGB 8-bit 画像を線形化して計算。全画面の平均輝度、暗部率 (Y<0.02)、白飛び率 (いずれかの8-bit成分≥254)、正規化した金属 ROI の平均輝度、暗部率、白飛び率を記録した。PFMの有限値率も全画像で記録し、全て1.0。低 spp の画像はノイズを含むため小差を意味づけない。
- `contact-sheet.png` は各シーンの baseline、全設定、露出解除、照明解除を横並びにした目視用一覧。

全画面の平均表示輝度と暗部率:

| シーン | モード | 平均輝度 | 全画面暗部率 | 金属ROI暗部率 |
|---|---|---:|---:|---:|
| studio | baseline | 0.064 | 34.3% | 15.6% |
| studio | high-key 全設定 | 0.090 | 22.1% | 0.0% |
| studio | low-key 全設定 | 0.035 | 58.2% | 61.5% |
| studio | backlight 全設定 | 0.066 | 56.3% | 59.6% |
| metal evaluation | baseline | 0.038 | 54.6% | 51.3% |
| metal evaluation | high-key 全設定 | 0.054 | 49.6% | 37.7% |
| metal evaluation | low-key 全設定 | 0.020 | 64.6% | 67.7% |
| metal evaluation | backlight 全設定 | 0.035 | 60.6% | 55.3% |

high-key は両シーンで平均輝度を上げ、暗部率を下げた。low-key は評価シーンで暗部率を baseline の54.6%から64.6%へ増やし、金属 ROI 平均は0.074から0.044へ下がった。ROI内の暗部率も51.3%から67.7%へ増えており、被写体ディテールを失う失敗候補である。backlight は studio の暗部率を34.3%から56.3%へ増やしたが、評価シーンの白飛び率は0.3%から0.4%にとどまり、狙った縁取り光を客観指標から確認できなかった。今回の単純な傾き変更は backlight の再現に失敗した例として扱う。ライティングの向きと画面上の分離を別のマスク指標で測っていないため、表現効果を断定しない。

解除比較では、たとえば evaluation の high-key で露出解除すると平均輝度は0.054から0.044、照明解除すると0.046へ低下した。low-key では露出解除が0.020から0.026、照明解除が0.029へ上げた。これらは変更成分が画像統計へ反映されたことを示すが、露出と照明の知覚寄与が線形または独立だとは示さない。backlight の露出解除は同設定の露出が元々0 EVなので同一画像となり、テストとしては no-op である。

## 限界

プリセットは手作りの小さなパラメータ例で、映画撮影の標準値を表さない。studio と金属の二場面だけであり、評価用シーンは一つだけ。シーン間で照明幾何や材質が異なるため、表示輝度の差をプリセットの一般性能と解釈できない。暗部率・白飛び率・ROI 平均は客観的な画像統計であって、high-key/low-key/backlight の意図が人に伝わったか、どれが好まれるかを示さない。人間の選好は未取得。
