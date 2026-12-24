
# 深度差分による多層 Monte Carlo

Issue #7 の候補として、深度2の画像と、4−2、6−4の差分を加算した。
各差分は同じ画素・標本 seed を使い、異なるレベルの推定には独立 seed を使う。
期待値は深度6の画像に望遠鏡和で一致する。各差分の分散 V と費用 C が既知なら、
固定費用での連続配分は n ∝ √(V/C)。今回は8 pilot の画像分散と描画時間から、
整数標本を限界分散減少/費用で貪欲に割り当てた。

CPU 64²、8 workers、camera IID、SAH/AVX2/compact8、光源 power。
直接法は32 spp。差分は二つの独立プロセスで同一 seed を描画して差し引く。
6評価 seed、Mitsuba 2048 spp × 2 の独立参照による補正 MSE。

|場面|配分 2 / 4−2 / 6−4|MLMC MSE|直接 MSE|描画 ms MLMC / 直接|壁 ms MLMC / 直接|
|---|---:|---:|---:|---:|---:|
|Cornell|60 / 5 / 1|.00724|.00918|22.92 / 22.96|136.34 / 50.09|
|GGX|49 / 7 / 3|.01452|.01055|24.80 / 24.19|144.43 / 46.18|

描画時間は各プロセスの render_ms の和、壁時間は別の交互7組の中央値で、
起動、保存、読込、合成を含む。CPU の並行負荷は制御していない。
pilot 描画は各場面約52〜53 ms、起動等はさらに必要。参照作成費用は除外。
Cornell の描画段階では MSE が低下したが、GGX では悪化し、
現実装の壁時間は両場面で増加した。共有 prefix を1回の経路で取得すれば
差分の再描画を省ける可能性があるが、その実装と等時間比較は未検証。
深度6より深い輸送の打ち切り誤差は両方式に共通して残る。

[各試行](measurements/depth-mlmc-cornell.json)・
[GGX](measurements/depth-mlmc-rough.json)・[壁時間](measurements/depth-mlmc-wall.json)。
再現: Release `build-x64/rt_render.exe` と Mitsuba を用意し、
`python tools/bench_depth_mlmc.py`、続いて `python tools/bench_depth_mlmc_wall.py`。
