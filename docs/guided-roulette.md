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

## 隣接パスのRR反対称ペア（実験）

`--rr-antithetic` は `--rr-depth` と組み合わせ、同じ画素の隣り合う標本 `2j` と `2j+1` のRR一様乱数を `U` と `1-U` にする。U は画素キー・ペア番号・深度から32-bit hashで作る。通常の乱数ストリームも同じ回数進めて、他のサンプル次元をずらさない。奇数SPPの最後の標本はペア相手を持たないが、単独の一様抽選として扱う。オプションは既定で無効。

各パスの生存確率 `q` は変えず、継続時の `beta/q` も維持する。U が一様なら各経路の限界分布は通常RRと同じで、打ち切り深度を固定した推定量の期待値を保つ。生存指示変数のペア共分散は非正だが、材質・光路の寄与まで含む画素分散が必ず減るとは限らない。レイ数やRR判定数そのものを減らす方法ではない。

Windows 11、Core i7-13700KF、Clang Release、1 worker、64²、32 spp、深度8、RR深度3、power light sampling、SAH/AVX2/compact8/near-auto。各場面48 seed、方式順を交互に反転。MSEはMitsuba 3 scalar_rgb 2048 spp の独立2参照に対する `mean((image-ref1)*(image-ref2))`。seed単位の対応ratioを10,000回 bootstrapした95%範囲。補正MSEの比とCPU render_msの比を分ける。

|場面|通常RR 補正MSE|反対称RR 補正MSE|MSE比 [95% bootstrap]|平均ms 通常 / 反対称|時間比平均|
|---|---:|---:|---:|---:|---:|
|rough（96 seedを2群で確認）|0.0118585|0.0118340|0.99794 [0.9956, 0.9998]|149.64 / 149.52|1.005|
|Cornell|0.0101121|0.0101020|0.99890 [0.9982, 0.9996]|149.20 / 149.66|1.012|

この設定では補正MSEの差は小さく、時間は同等からわずかな悪化まで揺れた。RR判定数もほぼ同じ（roughで平均約114,466回/画像）で、コスト削減は確認していない。2シーンの少数SPP・固定参照であり、最終画像の無偏性や他条件の収束を保証しない。DXRには変更を入れていない。

再現は `tools/bench_rr_antithetic.py`。比較データは `out/rr-antithetic-run4`、`run5`、`rr-antithetic-cornell` に生成する（出力先は既存なら上書きしない）。
