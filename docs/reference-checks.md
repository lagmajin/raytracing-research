# 参照元の再検証

2026-12-23 に [参照元の版](sources.json) と変更差分を確認した。
数値実験は Windows 11 の CPU と NumPy で実行した。合成場の結果を実画像の高速化率には換算しない。

## provable-skips

直接光の power heuristic で $p_B=c/\pi>0$ とすると、
$t=p_L/p_B$ に対して $(p_B/p_L)w_L=t/(1+t^2)\le 1/2$。
非負の反射率、放射輝度、経路重みと $0\le T,V\le1$ の下で、
省略した光源サンプルの各成分は $\|\beta\rho L_e\|_\infty/2$ 以下になる。
実装は選択後の密度と余弦から、より細かい上界を求める。

64 spp、深度 8、7 シードで基準、全影レイ検査、上界 0.01 を比較した。
全影レイ検査との最大画素差は両シーンで 0。上界による省略との最大差は
Cornell 型で 0.008188、霧で 0.002817 以下だった。
各試行で記録した画素上界以内であることを検査した。
中央値の描画時間比は Cornell 型で 1.0024、霧で 0.9902。
対応付き 95% 区間はそれぞれ 0.9357–1.0387、0.9858–1.0341 で、時間短縮は確認できない。
浮動小数点と PFM の丸めを含む厳密な区間保証はない。

## wavelet-render-research

128×128 の合成場で Haar の再構成と Parseval の関係を検査した。
粗い格子を制御変量に使う試験では、各推定に格子 256 点と残差 1024 点を使い、
1280 回の独立評価と比較した。200 試行の MSE 比は滑らかな場で 0.01689、
可視性の段差がある場で 0.02362 だった。格子だけの推定には偏りが残る。
評価回数を合わせた合成実験で、格子参照の時間やメモリ費用は測っていない。

既知の整数移動と遮蔽マスクを使う 100 試行では、最終フレームの平均 MSE は
新規サンプル 0.04006、未再投影 0.01161、再投影のみ 0.00889、
再投影と履歴検査 0.00412 だった。動きの推定誤差は含まない。
参照元の時間方向の境界検査では走査費用も問題になる。実シーンの増分更新は未検証。

## OzakiFluids

交互に並べた 20000 個の $10000.1$ と $-10000$ を合計した。
倍精度入力の高精度和は約 1000。FP16 に変換した入力の和は
FP32、FP64 で累積しても 0 だった。FP32 入力を FP64 で累積すると 996.09375。
入力時の丸めで失われた差は累積精度だけでは戻らない。
整数分割と復元による Ozaki 法そのもの、Tensor Core の速度は未実装と未測定。

## 再現

~~~powershell
.\.venv\Scripts\python.exe tools/check_direct_bounds.py --repeats 7 --report out/direct-bounds.json
.\.venv\Scripts\python.exe tools/analyze_direct_bounds.py out/direct-bounds.json
.\.venv\Scripts\python.exe tools/numerical_experiments.py --output out/numerical.json
.\.venv\Scripts\python.exe tools/gaussian_quadrature.py --output out/gaussian.json
.\.venv\Scripts\python.exe tools/temporal_experiment.py --trials 100 --out out/temporal.json
~~~

測定値は [直接光](measurements/direct-bounds.json)、
[数値精度と Haar](measurements/numerical-checks.json)、
[求積](measurements/gaussian-checks.json)、
[時間方向](measurements/temporal-checks.json) に保存した。
光源選択の報告と検証 PR は [移植判断](import-review.md#研究元への報告) を参照。
