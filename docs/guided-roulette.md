# 光源の重要度による経路打ち切り

[nuclear-transport-research](https://github.com/lagmajin/nuclear-transport-research) の重み窓を参考に、
経路の重みと光源位置から継続確率を決める CPU 試作を追加した。
[ADRRS の原論文](https://doi.org/10.1145/2897824.2925912) は随伴重要度を利用する。
この試作は光源中心の幾何学的な近似を使い、随伴方程式を解かない。経路分裂も未実装。

位置 $x$ で光源 $i$ の中心 $c_i$、法線 $n_i$、面積と輝度の積 $P_i$ から

$$G(x)=\sum_i\frac{P_i\max(0,n_i\cdot(x-c_i))}{\pi\|x-c_i\|^3}$$

を求める。受光面の向き、遮蔽、間接照明は含まない。中心と一致する項は省く。
継続確率は $q=\operatorname{clamp}(\max(\beta)\,\eta_{\mathrm{scale}}G(x)/T,0.05,0.95)$。
実装は 32 bit 乱数に合わせて上向きに量子化し、継続時に $\beta/q$ を使う。
$G=0$ でも $q>0$ なので、近似が見落とした寄与の支持を残す。
条件付き期待値は $\mathbb E[\mathbf1_{\mathrm{継続}}\beta/q]=\beta$。
固定深度の基準推定量に対する性質で、無限深度の打ち切り誤差は別に残る。

`--rr-depth 3 --rr-guide 1` で試せる。光源を毎回走査するため費用は光源数に比例する。
光源が遠い場合や間接光が支配的な場合は重要度の推定が悪化し、分散が増える。

## CPU 実測

64×64、64 spp、深度 8、7 シード。通常の RR は深度 3。
Windows 11、Core i7-13700KF、Clang Release、単一スレッド。
時間は描画ループの中央値。MSE は独立した Mitsuba 3 参照 2 枚から推定した。

| シーン | 方式 | ms | 補正 MSE | 時間比 | MSE 比 |
|---|---|---:|---:|---:|---:|
| Cornell 型 | 通常 RR | 325.96 | 0.005062 | 1 | 1 |
| Cornell 型 | T=1 | 303.43 | 0.006141 | 0.931 | 1.213 |
| Cornell 型 | T=5 | 300.40 | 0.006955 | 0.922 | 1.374 |
| 霧 | 通常 RR | 476.43 | 0.014068 | 1 | 1 |
| 霧 | T=1 | 398.50 | 0.022673 | 0.836 | 1.612 |
| 霧 | T=5 | 368.80 | 0.100748 | 0.774 | 7.161 |

霧の T=5 は時間が短い一方、少数シードで大きい誤差が出た。MSE 比の 95% 区間は
2.07–17.44 と広い。時間×MSE の比も 5.54 で、画質を考慮すると不利だった。
光源の幾何学的な代理値をそのまま導入する利点は確認できない。真の随伴場や
遮蔽を含む推定、前処理費用、分裂の効果は今後の検証対象。

~~~powershell
.\.venv\Scripts\python.exe tools/benchmark_guided_roulette.py --reference-dir out/direct_budget_refs --report out/guided-roulette.json
.\.venv\Scripts\python.exe tools/analyze_roulette.py out/guided-roulette.json
~~~

[全試行](measurements/guided-roulette.json)、[対応付き区間](measurements/guided-roulette-analysis.json)。
