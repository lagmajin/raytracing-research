# 多数光源の選択確率と費用

## 実験の狙い

光源の選択を一様、放射パワー、位置を考慮した推定の 3 方式で比較する。
多数の光源に対する選択確率の評価費用が、分散削減を打ち消すかを CPU パストレーサーで調べる。
本実験時点の DXR は一様選択。[後続の DXR 比較](transport-sampling.md)ではパワー、空間全走査、木を追加した。

放射パワーによる選択と空間的な光源選択は既存の重要度サンプリングの考え方である。
本実装は全光源を走査する簡易な位置依存方式を採用し、空間階層を使う方式との差を測る入口にする。

## 選択確率

光源 $i$ の面積を $A_i$、線形 RGB 放射輝度の輝度を $Y_i$ とする。
一様は $p_i=1/L$。パワー方式は $p_i=A_iY_i/\sum_j A_jY_j$ とする。
片面 Lambert 面光源の全放射パワーに共通の $\pi$ は正規化で消える。
$Y$ には線形 RGB の係数 $(0.2126,0.7152,0.0722)$ を使う。

位置依存方式では、光源中心 $c_i$、放射方向の法線 $n_i$、受光点 $x$ に対し

$$
s_i=A_iY_i\frac{\max(0,n_i\cdot(x-c_i))}{\|x-c_i\|^3},\qquad
p_i(x)=\frac{0.1}{L}+0.9\frac{s_i}{\sum_j s_j}.
$$

和がゼロまたは非有限なら一様へ戻す。中心による近似には遮蔽や受光面の向きを含めない。
10% の一様成分は近似が見落とす光源にも確率を残すための設定値で、最適性は未検証。
パワー方式は累積分布を構築して二分探索する。位置依存方式は選択と PDF 評価のたびに全光源を調べる。

面上の点は一様に選ぶ。点までの距離を $d$、光源側の余弦を $c_l>0$ とすると、
立体角に関する直接光サンプルの密度は $p_L=p_i(x)d^2/(A_i c_l)$。
BSDF または位相関数から光源へ到達した場合も、直前の散乱点で同じ $p_i(x)$ を評価する。
二つの手法を各 1 回使う power heuristic は $w_L=p_L^2/(p_L^2+p_B^2)$ と $w_B=1-w_L$。
同じ測度の密度を使い、非零の寄与が少なくとも一方の手法で到達可能なら、
期待値で二つの重み付き積分を足した値は元の積分になる。
これは実数演算と指定された有限深度の積分についての説明であり、浮動小数点やレイ原点の誤差は含まない。
寄与上界による追加省略を有効にした場合は、別途その偏りを評価する。

## 再現

```powershell
cmake --build build
ctest --test-dir build --output-on-failure
.\build\rt_render.exe scenes/many_lights.rt out/lights.pfm 64 42 8 --light-sampling spatial
.\.venv\Scripts\python.exe tools/light_sampling_benchmark.py --spp 64 --repeats 7 --reference-spp 4096 --match-budgets --out out/light_sampling_final
.\.venv\Scripts\python.exe tools/analyze_light_sampling.py out/light_sampling_final/report.json
```

生成シーンは同強度の色付き光源、光量の異なる光源、遮蔽物を追加した光源群を使う。
`tools/make_lights.py` で格子数とパターンを変更できる。
各方式の順序を入れ替え、指定したシード数で描画する。独立した Mitsuba 参照 2 枚の平均を比較に使う。
参照平均の雑音分散は 2 枚の差の二乗平均を 4 で割って推定し、補正 MSE も記録する。
有限試行で補正値が負なら 0 に丸めるため、その近傍では比が不安定になる。

描画時間は CPU の描画ループ、壁時計時間は起動・構築・保存を含む。
同一時間と同一画質の試行は、初回の中央値と補正 MSE からサンプル数を推定して別シードで測る。
離散サンプル数や参照雑音により目標に一致しないことがある。
全試行は `out/light_sampling/report.json` に保存する。

## 実測

Windows 11、Core i7-13700KF、Clang 22.1.3 Release、Mitsuba 3.9.1 scalar_rgb。
64×64、36 面光源、深度 8、64 spp、7 シード。参照は独立な 4096 spp を 2 枚。
CPU は単一スレッド。クロックとバックグラウンド負荷は固定していない。
$J$ は補正 MSE の平均と描画時間中央値の積。比の区間はシード対応の 10000 回ブートストラップによる参考値。
参照画像の不確かさは区間に含まれない。

| シーン | 方式 | 描画 ms | 補正 MSE | $J$ / 一様 | 比の 95% 区間 |
|---|---|---:|---:|---:|---:|
| 同強度・色違い | 一様 | 498.6 | 0.004456 | 1 | 1 |
| 同強度・色違い | パワー | 503.0 | 0.004450 | 1.008 | 0.844–1.116 |
| 同強度・色違い | 位置依存 | 545.9 | 0.003992 | 0.981 | 0.782–1.307 |
| 光量差 | 一様 | 514.6 | 0.016124 | 1 | 1 |
| 光量差 | パワー | 564.7 | 0.014561 | 0.991 | 0.882–1.045 |
| 光量差 | 位置依存 | 595.7 | 0.014120 | 1.014 | 0.740–1.151 |
| 遮蔽物あり | 一様 | 639.5 | 0.016254 | 1 | 1 |
| 遮蔽物あり | パワー | 666.8 | 0.014689 | 0.942 | 0.867–1.007 |
| 遮蔽物あり | 位置依存 | 727.4 | 0.014270 | 0.999 | 0.897–1.137 |

遮蔽物ありでは位置依存の描画時間が一様の 1.137 倍で、対応付き区間は 1.035–1.308 倍だった。
光量差シーンでは位置依存の補正 MSE が約 12.4% 減る一方、描画時間は約 15.7% 増えた。
時間と誤差の積について、どの方式にも明確な優位性は確認できない。
初回測定と予算合わせの測定で時間が大きく変動したため、小差の順位は確定しない。

予算合わせの別シードでは、光量差シーンの時間目標試行は一様 64 spp が 546.1 ms、
パワー 58 spp が 473.7 ms、位置依存 55 spp が 429.5 ms だった。
時間目標は一致していない。画質目標試行の補正 MSE は順に 0.016217、0.016675、0.016986。
全試行と壁時計時間は [測定 JSON](measurements/light-sampling.json) に保存した。
画像を生成した後は `analyze_light_sampling.py out/light_sampling_final/report.json --images-root out/light_sampling_final`
により色別の平均差も調べられる。

## CPU 光源ジオメトリ準備での面積再利用

Issue #16 の光源準備処理では、面の面積を `Primitive::area()` で計算した後、法線用に同じ `cross(u,v)` を再計算していた。`--cache-light-geometry` の場合は、キャッシュへ面積を入れるため `Primitive::area()` ももう一度呼んでいた。面のcross productを一度作り、その長さから面積を得て、powerとgeometry cacheで共有するようにした。三角形は同じ面積ベクトル長に0.5を掛け、球は従来の `Primitive::area()` の式を使う。

| 条件 | 旧 median | 変更 median | 新版/旧版 paired比 median |
|---|---:|---:|---:|
| cache無効 | 1,994.9 ns / prepare | 1,994.0 ns / prepare | 1.001 |
| cache有効 | 3,156.0 ns / prepare | 3,129.2 ns / prepare | 0.980 |

Windows 11、Core i7-13700KF、Clang 22.1.3 Release。256 quad emitterの同一probeで、warmup 100回後 `prepareLights()` を12,000回、7組の旧版・新版を測った。cached modeは6/7組で新版が速く、paired比の範囲は0.973〜1.007。cache無効の比は1付近で、測定上の短縮を確認できない。cache有効でも効果は約2%に限られ、ライトツリー構築やrender時間は含まない。

数値同値性は256個のtriangle / quad emitterを交互に用意し、light power、方向、cached area/vectorのdouble bit hashで照合した。旧版・変更版はcache無効時 `fa56c90a4d7b9493`、有効時 `5a9984ea1aedb3fb` で一致。`light_tree` probeの12行のchecksumと `light_tree` / `emissive_mesh` testも一致・passした。これはCPU準備段階の合成測定で、発光球やレンダー全体の高速化率を示さない。

## 黒色 emitter の影レイ早期終了

Issue #16 のCPU光源選択からの追加候補として、選択済みlightのmaterial RGBが全て厳密に0なら、影レイを構築・交差検査しても寄与は必ず0になることを利用した。light選択と面上標本の乱数を従来どおり消費した後に終了するため、後続のPRNG列は保つ。`--eager-shadows` は従来どおり影レイを走らせる。

Cornellを65×65へ変更し、既存の白色area lightに黒色quadを1枚足した。uniform light selection、4 spp、depth 5、1 worker、resident 3、AVX2 compact8、seed 42。通常カメラ標本に加えて `--edge-pilot 4` の中央標本passも含む。旧版・変更版を7組実行した。

| 指標 | 旧版 | 変更版 | 差 |
| --- | ---: | ---: | ---: |
| shadow query数 | 44,403 | 22,115 | 50.2%減 |
| skipped shadow数 | 14,526 | 36,814 | +22,288 |
| render時間中央値 | 31.70 ms | 27.52 ms | paired時間比中央値0.867（13.3%減） |

PFMは7/7組でbyte完全一致。速度比の範囲は0.761〜1.318で、短い測定のばらつきが大きい。黒色lightが実際に選ばれたこの合成条件でのshadow query削減が確実な効果で、render時間の中央値差は一般的な高速化率とみなさない。`--eager-shadows` では旧版・変更版のPFMと統計が一致し、shadow 58,929、skipped 0だった。`rt_tests`、`light_tree`、`emissive_mesh`もpass。

## 参考

- [Veach と Guibas の MIS](https://graphics.stanford.edu/papers/combine/)
- [PBRT の Light Sampling](https://pbr-book.org/4ed/Light_Sources/Light_Sampling)
- 参照元と検討したコミットは [sources.json](sources.json) に記録する。
