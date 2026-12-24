# Ray Cone と ReSTIR DI の初期検討

Issue #26 の二項目は別々に評価する。Ray Cone の一次研究は、画素由来のレイ幅と反射・屈折後の広がりを使ってテクスチャLODを選び、等方なフットプリントによる過剰ぼけも起きうると説明している。ReSTIR DI は候補の重み付き再標本化に空間・時間再利用を重ねる別の仕組みである。[Ray Cone論文](https://jcgt.org/published/0010/01/01/)、[ReSTIR原論文](https://research.nvidia.com/labs/rtr/publication/bitterli2020spatiotemporal/)。このリポジトリには今回どちらの論文コードも複製していない。

## 現在の接続点と不足

- `.rt` scene と `Material` に色はあるが画像テクスチャ、UV、mipmapはない。HLSLにもtexture samplingはない。したがってRay ConeはLOD関数だけ足しても見た目を検証できず、テクスチャ記述・UV割当・mip画像・CPU/Mitsuba参照とGPU読み込みが先に要る。
- C++ `Ray` は原点・方向・区間だけで、幅・spreadや微分を伝播しない。HLSL経路にもcone値はない。最初の限定実装ではピンホール一次レイの画素角から幅を初期化し、理想鏡面・屈折での更新は別検証にする必要がある。
- 直接光は `Scene::sampleLight` で面光源を選び、光源面上を一様標本化してshadow rayとBSDF MISを評価する。時間・空間reservoirはない。現在のlight treeや光源CDFは候補提案で、ReSTIRの標本・正規化・履歴ではない。

## CPUでの単画素RIS式の予備検査

`rt_restir_di_cpu_probe` は画素中央レイの一次ヒットが拡散面の点だけで、一回反射の直接照明を測る。各面光源を一様選択し面上を一様標本化する。面積測度の提案密度を `q_i`、可視性をまだ含まないRGB積分項を `g_i` とすると、スカラーtargetを `t_i = luminance(g_i)` として候補重み `w_i=t_i/q_i` を使う。`mis` モードでは `g_i` に光源側のpower-heuristic重みも含め、独立なcosine-BSDF標本のBSDF側MIS寄与を足す。M候補の重み付きreservoirからyを選び、可視性Vを一度だけ調べた光源側出力は

`estimate = (sum(w_i) / M) * g_y * V_y / t_y`.

発光色・反射率は非負なので、targetがゼロならRGB積分項もゼロとなり、この限定場面では正の寄与を支持から落とさない。候補選択確率 `w_i/sum(w)` と組み合わせると、候補集合の平均 `g_i V_i / q_i` の推定量になる。ここでは候補は同じ提案分布から独立に生成する。これは初期候補だけのRISであり、空間・時間再利用や履歴補正、既存パストレーサーへの統合は実装していない。

RTX 4070 Ti搭載PC上のCPU実行で、`scenes/cornell.rt`、8×8の固定拡散受光点、256 seedを比較した。参照は各矩形光源を64²/128²/256²の等面積midpoint格子で積分し、各点で可視性を調べた。256²参照に対する線形RGB相対RMSEは通常の一候補NEEとRIS M=1がともに0.0209409、RIS M=8が0.00738943。M=1のNEEとの差は、同一seedの各推定で最大L2差 `3.85e-16` だった。

| 光源グリッド | NEE relRMSE | RIS M=1 relRMSE | RIS M=8 relRMSE | RIS M=8 / NEE 平均標本分散 |
|---:|---:|---:|---:|---:|
| 64² | 0.0209775 | 0.0209775 | 0.00743493 | 0.25016 |
| 128² | 0.0209602 | 0.0209602 | 0.00741743 | 0.25016 |
| 256² | 0.0209409 | 0.0209409 | 0.00738943 | 0.25016 |

grid refinementで参照に対する値は小さく変化したが、この粗い比較だけで積分誤差が消えたとはいえない。分散は64点それぞれの256 trialをRGB成分で平均した標本分散。各方式は出力ごとにshadow rayを1本なので、NEE/RIS M=1/RIS M=8はいずれも16,384本。ただしRIS M=8は初期候補を131,072個評価し、NEEの16,384個に対し8倍、追加7候補/出力である。候補生成・target評価の時間と多灯・遮蔽・動的履歴の性能は未評価。2回の計時は参照積分256²が0.628〜0.676 s、3方式の標本処理全体が17.45〜17.92 msだった。小差のCPU時刻から性能結論は出さない。

## BSDFとのMISを含む予備比較

`mis` モードは各固定受光点で、光源面サンプル＋power heuristicに加えて独立なcosine-BSDF方向サンプルを1本評価する。RIS候補のtargetにも光源側MIS重みを含め、BSDF側のMIS標本は変更しない。Cornell 64点×256 seedではNEE+BSDF MISとM=1 RIS+同じBSDF標本が各seedで最大L2差 `3.85e-16`。midpoint参照128²に対する相対RMSEは通常NEE 0.0208109、RIS M=8 0.00730295、RGB標本分散比は0.25251。両方式とも光源側可視性rayが16,384本、BSDF方向rayも16,384本。M=8は光源候補評価を16,384から131,072へ増やす。

多灯条件として `many_lights.rt` の36面光源と50固定拡散点、128 seed、各光源32² midpoint参照でも同じM=1一致を確認。NEE+BSDF MISの相対RMSEは0.147919、RIS M=8は0.0721565、標本分散比は0.16370。可視性rayは各方式6,400本、BSDF rayも各6,400本。M=8は候補を6,400から51,200個へ増やす。32²参照グリッドから同seedの64²へ上げるとRMSEはNEE 0.159973204→0.159977540、RIS M=8 0.070215480→0.070210924で僅かに変化した。midpoint参照は厳密解ではない。

## 候補数と費用の監査

候補数Mを1, 2, 4, 8, 16, 32, 64と変え、同じ受光点・seed数・参照格子で比較した。追加の高サンプル再測定ではCornellが64点×2048 seed、midpoint 128²、多灯が50点×1024 seed、36灯それぞれmidpoint 32²。M=1はNEEとseedごとに一致し、Mを増やすごとに候補評価数だけがM倍、最終可視性rayとBSDF rayは各方式で同じだった。

| シーン | seed | M | NEE分散に対するRIS分散 | 相対RMSE NEE → RIS | RIS候補評価 / NEE |
|---|---:|---:|---:|---:|---:|
| Cornell | 2048 | 8 | 0.24141 | 0.006902 → 0.001921 | 8× |
| Cornell | 2048 | 64 | 0.14493 | 0.006902 → 0.001310 | 64× |
| 36灯 | 1024 | 8 | 0.17075 | 0.051167 → 0.023415 | 8× |
| 36灯 | 1024 | 64 | 0.06693 | 0.051167 → 0.018902 | 64× |

分散比は固定出力数あたりで、M=64ではCornellで約85.5%、36灯で約93.3%小さくなった。一方、候補生成・target評価は64倍である。影レイ数の削減だけを見て高速化とはいえず、等時間・等候補評価数の画質比較もまだしていない。中点参照には有限格子誤差があり、RMSEには有限seedの揺れも含む。単回のCPU計時は方式ごとに独立・交互計時しておらず性能結論には使わない。

初回の `mis` 実装では、BSDF方向が発光面の裏側から当たった寄与まで加算していた。Cornellで参照平均輝度0.1152に対し推定平均0.3268、相対RMSE 7.06と明確に破綻した。既存 `trace` と同じ `dot(lightNormal, -rayDirection)>0` の片面発光判定を加えると上記の値へ戻った。この反例は、MISのpdfだけを一致させても、光源の片面性と支持領域が揃わなければ推定量が異なることを示す。

再現:

```powershell
cmake --build build-agility --target rt_restir_di_cpu_probe -j 8
build-agility/rt_restir_di_cpu_probe.exe scenes/cornell.rt 256 256 8
build-agility/rt_restir_di_cpu_probe.exe scenes/cornell.rt 256 128 8 mis
build-agility/rt_restir_di_cpu_probe.exe scenes/many_lights.rt 128 32 8 mis
```

参考資料は公開論文のみを見ており、外部実装コード・バイナリを取り込んでいない。次は候補PDF、targetのゼロ支持、発光形状、可視性と既存MISの取り扱いを独立に監査する。その後、seedを増やし、別の光源配置・遮蔽場面で基準の安定性を確かめてからDXR化を判断する。Ray Cone側は、まず小さなchecker textureと明示UV/mipを追加できるかを別の設計として進める。
