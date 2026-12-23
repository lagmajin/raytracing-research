# 直接光の経路別誤差予算

参照元の [276](https://github.com/lagmajin/provable-skips/blob/master/experiments/rendering/276-mis-budget/note.md)
から、各経路の省略上界を予算内に収める方法を CPU 版に移植した。
元の実験で全経路が予算を共有していた点は
[Issue #1](https://github.com/lagmajin/provable-skips/issues/1) と
[修正 PR #2](https://github.com/lagmajin/provable-skips/pull/2) に記録する。

## 条件と上界

拡散面の余弦重点サンプリングと光源サンプリングを各 1 回使う。
$p_B=c/\pi>0$、$t=p_L/p_B$ とすると、光源側の係数は

$$
\frac{c}{\pi p_L}\frac{p_L^2}{p_L^2+p_B^2}
=\frac{t}{1+t^2}\le\frac12.
$$

非負の経路重みと放射輝度、透過率 $0\le T\le1$ を仮定する。
実装では選択後の密度と余弦から、より小さい候補上界
$B=\|\beta\rho L_e\|_\infty(c/(\pi p_L))w_L$ を使う。
均質媒質の位相関数でも位相密度を用いた同じ比を使う。

`--direct-budget E` は各カメラ経路の開始時に残額を E に戻す。
$B$ が残額以下なら影レイを省き、残額から $B$ を引く。
実数演算では残額が負にならず、省略した上界の和は E 以下になる。
同じ乱数と経路を保つため、1 画素の平均でも各色の差は E 以下となる。
固定しきい値 `--direct-bound E/D` も、深度 D で 1 経路あたり最大 D 候補なら同じ上界を持つ。

到着順の予算方式が常に多く省く保証はない。D=3、候補が順に
$0.9E,0.2E,0.2E$ なら、予算方式は 1 件、固定しきい値は 2 件を省く。
浮動小数点の外向き丸めは実装していないため、厳密な区間保証は未確立。
省略後に経路や MIS 重みを変える場合にも、この比較の証明はそのまま使えない。

## CPU と参照画像

Windows 11、Core i7-13700KF、Clang Release、単一スレッド。
64×64、64 spp、深度 8、E=0.01、固定閾値 E/8、7 シード。
実行順をシードごとに入れ替えた。Mitsuba 3 の独立した 4096 spp 画像 2 枚を平均して比較した。
参照の雑音は残る。時間は描画ループの中央値で、構築と保存を含まない。

| シーン | 方式 | 平均省略候補数 | 描画 ms | 参照 MSE |
|---|---|---:|---:|---:|
| Cornell 型 | 基準 | 0 | 413.520 | 0.00511206 |
| Cornell 型 | 固定 | 26,777 | 421.677 | 0.00511208 |
| Cornell 型 | 経路予算 | 112,462 | 398.611 | 0.00511303 |
| 霧 | 基準 | 0 | 568.154 | 0.01275923 |
| 霧 | 固定 | 6,969 | 578.642 | 0.01275924 |
| 霧 | 経路予算 | 65,136 | 564.599 | 0.01276011 |

経路予算は固定方式の約 4.20 倍と 9.35 倍の候補を省いた。
時間比は順に 0.9453 と 0.9757。対応付きブートストラップの 95% 区間は
0.8595–1.0209 と 0.9757–1.0536 で、時間短縮は確定できない。
参照 MSE はわずかに増えた。区間は参照画像の不確かさを含まない。
すべての試行で基準との最大画素差が記録上界以内、かつ上界が E 以内であることを検査した。
同一時間やより高い spp での画質は未測定。GPU 版には未移植。

## 再現

~~~powershell
New-Item -ItemType Directory -Force out/direct_budget_refs
foreach ($scene in @("cornell", "fog")) {
    .\.venv\Scripts\python.exe tools/reference.py render "scenes/$scene.rt" "out/direct_budget_refs/${scene}_ref.pfm" --spp 4096 --depth 8 --seed 19
    .\.venv\Scripts\python.exe tools/reference.py render "scenes/$scene.rt" "out/direct_budget_refs/${scene}_ref2.pfm" --spp 4096 --depth 8 --seed 9019
}
.\.venv\Scripts\python.exe tools/check_direct_budget.py --reference-dir out/direct_budget_refs --report out/direct-budget.json
.\.venv\Scripts\python.exe tools/analyze_direct_budget.py out/direct-budget.json
~~~

[全試行](measurements/direct-budget.json) に省略数、画素差、参照雑音の推定を保存した。
