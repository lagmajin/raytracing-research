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

## 単一画像の DXR 1.1 比較

[Issue #1](https://github.com/lagmajin/raytracing-research/issues/1) の追試。ゼロ寄与省略を維持し、追加方式の既定採用は保留。RTX 4070 Ti、64×64 Cornell、深度 8、統計あり、履歴なし、64 spp。時間は GPU dispatch の中央値、他は 9 シード平均。AS 構築や入出力は除く。

|方式|影レイ/枚|ms/枚|補正 MSE|基準より速い回数|対応時間比の中央値|
|---|---:|---:|---:|---:|---:|
|ゼロ寄与省略|767725|1.707|.00529525|—|1|
|経路予算 .01|655305|1.936|.00529640|2/9|1.013|
|確率発射 τ=.1|445255|2.149|.00531355|5/9|.988|

確率発射は本数を 42.0% 減らしたが、時間の中央値は 25.9% 増え、対応する時間比の中央値は 1.2% 減った。分岐・乱数・上界評価を含む費用は発射数だけでは予測できない。時間のばらつきが大きく、安定した短縮や悪化は断定しない。確率発射の MSE は全 9 回で増えた。

- 経路予算は省略上界を経路ごとに差し引く。実数演算で各色の省略量は予算以下。FP32 の厳密保証はなく、観測した画素の最大絶対差 .005485、報告上界の最大 .006181。基準との平均符号付き差は −.0008414。
- 確率発射は上界と τ の比を 1 で制限し 24 ビット格子で正に切り上げ、別の乱数列で抽選して逆確率補正する。平均差 +.0000114、シード間の標準誤差 .0000232。経路別の決定的な誤差保証はない。全方式で同一シードのバウンス数が一致した。
- 調整 seed 601–603 で τ=.02,.1,.5 の時間中央値と平均 MSE の積を比較。最小の .1 を固定し、評価 seed 701–709 で方式順をシャッフルした。独立した Mitsuba 4096 spp 参照 A,B で (画像−A)(画像−B) を全成分平均した。
- **線形補間による試算**。32,64,128 spp の隣接点を使い、基準時間 1.707 ms での MSE は予算 .007389、確率 .006954。基準 MSE .00529525 までの時間は予算 1.937 ms、確率 2.162 ms。時間の変動と粗い標本間隔に依存し、同一条件での実測ではない。

[参照生成](direct-budget.md) 後に python tools/bench_dxr_shadow.py で再測定できる。[全測定値](measurements/dxr-shadow.json)。単一画像の rt_dxr に --direct-budget 0.01 または --shadow-roulette 0.1 を指定する。

## DXR 1.1 の同一時間追試（8参照・holdout 12 seeds）

前節の 9 seeds 比較を別の参照画像集合で追試した。RTX 4070 Ti、driver 621.47、Cornell 64×64、深さ 8、統計あり・履歴なし、τ=.1。基準とrouletteの両方を64 sppで描き、resident dispatchを各seedで11回測定した。pilot seeds 601/603/607/613/617で基準64 sppの時間中央値に最も近いroulette sppを、32/40/48/56/64/72/80から選んだところ64 sppだった。holdout seeds 701/709/719/727/733/739/743/751/757/761/769/773で順をシャッフルして再評価した。

|方式|spp|holdout GPU ms中央値|補正 MSE 平均|影レイ中央値|
|---|---:|---:|---:|---:|
|ゼロ寄与省略|64|2.1612|.00478649|768,038|
|確率発射 τ=.1|64|2.0982|.00480448|445,523|

同じseedごとのGPU時間比（roulette / zero）の中央値は **.9717**、seedを再標本化した95%区間は **.9674–.9750**。時間は約2.8%短く、影レイ数の中央値は42.0%減った。一方、同じseedごとの補正MSE差（roulette−zero）の平均は **+0.0000180**、seed bootstrap 95%区間は **+0.0000152–+0.0000208**で、roulette側の推定誤差がわずかに高かった。これはcross-reference推定の数値であり、知覚画質の差とは断定しない。時間とMSEの両方を照合すると、この条件では短い時間で同等の画質だったとは言えない。

MSEは独立したMitsuba 4096 spp参照8枚（seed 19, 9019, 19019, 29019, 39019, 49019, 59019, 69019）との全ペア差積平均。reference noise floor推定は1.059e-5。全holdout seedでバウンス数は一致した。seedごとの時間比とMSE差、11 dispatchの生時間、ray数は[measurement JSON](measurements/dxr-shadow-equal-time-cornell.json)に保存。

再現には先に[direct-budgetの参照2枚](direct-budget.md#再現)を作り、追加6枚を用意する。

```powershell
$refSeeds = @(19019, 29019, 39019, 49019, 59019, 69019)
for ($i = 0; $i -lt $refSeeds.Count; ++$i) {
    $number = $i + 3
    $path = "out/dxr-shadow-equal-time/cornell_ref$number.pfm"
    ./.venv/Scripts/python.exe tools/reference.py render scenes/cornell.rt $path --spp 4096 --depth 8 --seed $refSeeds[$i]
}
python tools/bench_dxr_shadow_equal_time.py
```

これは同じ時間帯に揃えるpilot/holdout手順を含むDXR GPU dispatch測定で、AS build、PSO、readback、submit wall timeは時間指標に含めない。出力差と異なるMSE集計のため、前節の9-seed値とは直接混ぜずに扱う。
