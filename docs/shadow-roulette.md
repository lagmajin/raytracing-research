# 確率的な影レイの省略

直接光候補の非負な各色の寄与を $X$、可視性を調べる前に得られる上界を $B$ とする。
固定省略は $B\le\tau$ の候補を捨てる。確率的省略は $q=\min(1,B/\tau)$ で候補を残し、
残した寄与を $X/q$ とする。上界は [経路誤差予算](direct-budget.md) と同じ式を使う。
`--shadow-roulette TAU` を指定する。固定省略と経路予算とは併用できない。

$B>0$、$I\sim\mathrm{Bernoulli}(q)$ で、残す抽選が候補の寄与と条件付きで独立なら、

$$\mathbb E[IX/q\mid X,B]=X,\qquad
\operatorname{Var}(IX/q\mid X,B)=X^2(1/q-1).$$

$B=0$ なら仮定の下で $X=0$ なので抽選を省ける。$B>0$ には正の確率が必要になる。
実装は 32 bit 乱数に合わせて確率を上向きに量子化し、実際に使う確率で割る。
影の抽選には経路用と別の疑似乱数列を使う。実数上の期待値の性質であり、
有限精度や疑似乱数による誤差まで厳密に保証するものではない。

## CPU 実測

Windows 11、Core i7-13700KF、Clang Release、単一スレッド。64×64、深度 8。
独立した Mitsuba 3 の 4096 spp 参照 2 枚を使用した。MSE は 2 枚との差の積で参照雑音を
補正した推定値。参照画像の不確かさや実装間の系統差は残る。時間は描画ループの中央値で、
構築・保存を除く。方式の実行順を入れ替え、7 シードで比較した。

τ=0.5 のパイロットから時間・画質を狙う spp を決め、別の 7 シードで確認した。

| シーン | 条件 | spp | ms | 補正 MSE | 影レイ平均 |
|---|---|---:|---:|---:|---:|
| Cornell 型 | 基準 | 64 | 487.98 | 0.004845 | 767,896 |
| Cornell 型 | 時間目標 | 79 | 490.37 | 0.004269 | 173,559 |
| Cornell 型 | 画質目標 | 73 | 453.85 | 0.004708 | 160,361 |
| 霧 | 基準 | 64 | 674.77 | 0.013508 | 1,189,645 |
| 霧 | 時間目標 | 81 | 705.45 | 0.010662 | 313,254 |
| 霧 | 画質目標 | 66 | 572.92 | 0.013308 | 255,285 |

画質目標の時間比は Cornell 型 0.930、霧 0.849。対応付きブートストラップの 95% 区間は
それぞれ 0.911–0.963、0.792–0.852。MSE 比は 0.972、0.985 で、区間は
0.928–1.019、0.960–1.010。画質が等しいという厳密な保証はない。
同じ 64 spp の試行では τ=0.5 の MSE は基準比 1.136、1.017 だった。
省略数だけでは速度を予測できない。抽選、上界の評価、残ったレイの費用が加わる。
GPU と多数光源での効果は未測定。$X$ が小さくない候補を低い確率で残すと分散が増える。

## 再現

参照画像の生成は [経路誤差予算](direct-budget.md#再現) を参照。

~~~powershell
.\.venv\Scripts\python.exe tools/benchmark_shadow_roulette.py --reference-dir out/direct_budget_refs --report out/shadow-roulette.json
.\.venv\Scripts\python.exe tools/analyze_roulette.py out/shadow-roulette.json
.\.venv\Scripts\python.exe tools/validate_shadow_roulette_budgets.py out/shadow-roulette.json --reference-dir out/direct_budget_refs
.\.venv\Scripts\python.exe tools/analyze_roulette.py out/shadow-roulette-budgets.json --output out/shadow-roulette-budgets-analysis.json
~~~

[全試行](measurements/shadow-roulette.json)、[画質・時間目標](measurements/shadow-roulette-budgets.json)、
[区間](measurements/shadow-roulette-budgets-analysis.json) を保存した。
