# 多重散乱のトレースを少ないプローブで推定する

[rendering-research-sub1 の Hutchinson 推定](https://github.com/lagmajin/rendering-research-sub1) を、
合成輸送行列の診断に適用した。画像の画素値を直接推定する方法ではない。

非負の対称行列 $K$ の行和を 0.75 以下、対角を 0 とする。
$A=K(I-K)^{-1}=K+K^2+\cdots$ は全バウンスの作用素である。
対角の和を知っている $K$ を引き、$R=A-K=K^2(I-K)^{-1}$ と置く。
$\operatorname{tr} A=\operatorname{tr} R$ なので、どちらも同じ量を推定する。

独立なラデマッハ変数 $z_i\in\{-1,1\}$ に対して
$\mathbb E[z^TAz]=\operatorname{tr}A$。
対称行列 $A$ なら 1 プローブの分散は $2\sum_{i\ne j}A_{ij}^2$ となる。
残差の非対角成分が小さいと分散が減る。常に小さくなる保証はない。
ガウスプローブの分散は $2\|A\|_F^2$ で、対角の変動も加わる。

## CPU 合成実験

96×96 の対称な非負行列、400 試行。32 プローブのラデマッハ推定で、
相対 RMSE は全バウンス 0.250、既知の 1 バウンスを引く方式 0.107 だった。
MSE は 0.16573 から 0.03047 に低下した。プローブ計算は前者が行列積 1 回、
後者が 2 回と線形方程式の解法を使う。両者とも解法は 1 回である。

密行列を使う 7 回の時間中央値は、厳密な密行列法 0.257 ms、全バウンス 32 プローブ
0.165 ms、残差 32 プローブ 0.201 ms。精度が異なるため、この時間だけでは優劣を決められない。
密行列が手元にある小規模問題では厳密なトレースも有力。実シーンの可視性評価や GPU は未測定。

~~~powershell
.\.venv\Scripts\python.exe tools/transport_trace_experiment.py --report out/transport-trace.json
~~~

[全結果](measurements/transport-trace.json)。

[参照元への報告](https://github.com/lagmajin/rendering-research-sub1/issues/6)と
[再現コードの PR](https://github.com/lagmajin/rendering-research-sub1/pull/7)では、
既存の説明式の修正案も提出した。既存実験の実行本体は正しい。
