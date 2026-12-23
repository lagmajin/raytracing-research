# 視線・照明とカメラ標本を全画面誤差で選ぶ

RTX 4070 Ti、DXR 1.1 inline、64²、深さ8。参照は Mitsuba 3 scalar_rgb 2048 spp × 2（seed 321,654）の平均。全画面は線形 RGB の相対 RMSE、輪郭は参照を [0,1] に制限して RGB 平均の勾配が上位10%の画素で同じ指標を計算した。境界以外の明暗差も含む。各表は誤差の seed 平均、時間中央値 ms。生データは [測定フォルダ](measurements/lighting)。

## 1 視線・粗さ・照明分布

材質 ggx:lit は光源ごとに中心方向と鏡面反射方向の内積、投影面積/距離²、入射余弦、発光強度の最大成分を計算。鏡面方向に近い小光源の重み付きスコア A を lightingMix で求め、VNDF 比を clamp(2.5(0.54−α+0.15(1−視線余弦)+0.16A),0,0.95) とした。遮蔽を無視し光源数に比例する。余弦成分を残し、直接照明 MIS と継続経路で同一の混合密度を使用。照明項はヒューリスティック。光源面積に反比例して輝度を調整した1灯の検証で、多光源は未検証。

|シーン α|余弦 %|粗さ選択 %|照明込み %|GPU ms 同順|
|---|---:|---:|---:|---|
|broad .18|8.512|6.385|6.383|1.994 / 2.026 / 2.039|
|side .42|11.182|11.170|11.172|1.994 / 2.213 / 2.042|
|small .17|10.627|10.478|10.480|2.035 / 2.075 / 2.098|
|rough .65|6.691|6.691|6.691|2.015 / 2.144 / 2.060|

32 spp、seed 81–85。粗さ選択に対する追加効果は小さく既定採用を見送る。

## 2 全画面の最適化

choose_lighting.py は同じシーン・同じ spp で各候補の全画面平均 (I−R₁)(I−R₂) を最小化。参照2枚が独立かつ不偏なら参照分散の加算分が期待値で消える。オフラインの参照付き選択で、実行時の自動適応ではない。方向は seed 81–82 で選び、83–85 で確認。4件とも粗さ選択（同点を含む）。余弦比は broad 0.733、side 0.999、small 0.990、rough 1.000。カメラは seed 61 で選択し62–63で確認。GPU の9条件中8件は層化、小光源4 spp だけ対偶。検証相対 RMSE の独立一様比は0.362–0.712。候補試行の壁時計合計は choices.json に保存。参照生成費用は含まない。

## 3 画素内の層化（Issue #4）

--camera-iid、--camera-pair、--camera-strata は画素・標本ごとに乱数を初期化し、どの方式も最初の2乱数を消費。後続経路の乱数の開始位置を合わせる。等面積の正方格子に1点ずつ一様配置するので平均は不偏。非平方数なら iid と同じで CPU・GPU の7 spp でバイト一致を確認。追加画像バッファ0バイト、標本ごとの乱数初期化、除算、剰余が増える。既存の既定と CPU --antithetic-camera は別枠で測定。CPU の Cornell 16 spp では従来9.63% → 層化4.24%。GPU 16 spp の同一乱数開始で一様11.36%、対偶5.87%、層化4.58%。小光源4 spp は対偶19.44%、層化23.52%。カメラだけで後続経路の分散は除けない。

初回 GPU 計測に30 ms超の変動があったため、別 seed 211–215 で各方式の実行順を混ぜた追試を採用。従来64 spp → 層化16 spp。wire は細い斜め四角形を追加。small は両者とも ggx:lit。総時間はプロセス起動、入力、構築、転送、描画、出力、終了を含み、参照生成は別。GPU 時間は dispatch のみ。

|場面|全画面 %|輪郭 %|GPU ms|総 ms|
|---|---|---|---|---|
|Cornell|5.19 → 4.76|13.15 → 11.42|3.60 → 1.87|399.9 → 404.7|
|wire|5.21 → 4.71|12.66 → 10.82|4.11 → 2.19|394.6 → 382.5|
|small|6.94 → 9.28|6.90 → 9.15|4.93 → 2.83|437.3 → 385.7|

small は別測定の36 spp で4.34%、2.31 ms、401.5 ms。従来画質以上を満たす離散点の比較で厳密な損益分岐ではない。GPU 時間は標本数に対し非単調な場合もあり、総時間短縮は一律に主張できない。層化は条件付き採用。 [追加研究](https://github.com/lagmajin/rendering-research-sub1/issues/13) と [分散検証](https://github.com/lagmajin/rendering-research-sub1/pull/14)。

## 再現

~~~powershell
python tools/bench_lighting.py --refs
python tools/bench_lighting.py
python tools/bench_lighting.py --camera
python tools/bench_lighting.py --camera --cpu
python tools/bench_lighting.py --baseline
python tools/bench_lighting.py --baseline --cpu
python tools/bench_lighting.py --matched
python tools/check_strata.py
python tools/choose_lighting.py
~~~

新着 #5 階層 majorant、#6 等角混合、#7 MLMC、#8 二次モーメントのスペクトル半径は別の検証課題。
