# Ray Cone と ReSTIR DI の初期検討

Issue #26 の二項目は別々に評価する。Ray Cone の一次研究は、画素由来のレイ幅と反射・屈折後の広がりを使ってテクスチャLODを選び、等方なフットプリントによる過剰ぼけも起きうると説明している。ReSTIR DI は候補の重み付き再標本化に空間・時間再利用を重ねる別の仕組みである。[Ray Cone論文](https://jcgt.org/published/0010/01/01/)、[ReSTIR原論文](https://research.nvidia.com/labs/rtr/publication/bitterli2020spatiotemporal/)。このリポジトリには今回どちらの論文コードも複製していない。

## 現在の接続点と不足

- 調査開始時点では `.rt` scene と `Material` に汎用画像 texture、mesh UV、mipmap がなく、通常の `Material` / CPU `Ray` に Ray Cone を接続しても検証できなかった。
- その後 DXR に `--checker fixed|cone` の限定経路を追加した。256²の合成 checker、world-axis projection、9段 mip に限り、Ray Cone の LOD を選べる。checker の固定 mip / cone と、CPU独立プローブの平面・鏡・球面反射・球面屈折は [docs/ray-cone-probe.md](ray-cone-probe.md) に記録した。
- Ray Cone は一次画素角から初期化し、交差距離、球面曲率、屈折倍率、拡散/GGX の近似 spread を使う。等方 mip、world-axis 投影、理想化した形状に限定され、汎用画像と mesh UV、異方性、粗面の正確な微分伝播は未対応。
- 同一目標画質の holdout 比較では低 spp の画質改善は出たが、GPU時間の短縮を確認できなかった。したがってこの経路は任意の研究用実装で、既定採用の根拠はない。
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

grid refinementで参照に対する値は小さく変化したが、この粗い比較だけで積分誤差が消えたとはいえない。分散は64点それぞれの256 trialをRGB成分で平均した標本分散。候補評価はNEE/RIS M=1が16,384回、RIS M=8が131,072回。実際に可視性判定まで進んだ影rayはNEE 12,381本、RIS M=1 12,381本、RIS M=8 12,707本、空間RIS M=8 12,733本だった。target がゼロなら visibility query を行わないため、出力数と影ray数は一致しない。候補生成・target評価の時間と多灯・遮蔽・動的履歴の性能は未評価。2回の計時は参照積分256²が0.628〜0.676 s、3方式の標本処理全体が17.45〜17.92 msだった。小差のCPU時刻から性能結論は出さない。

## BSDFとのMISを含む予備比較

`mis` モードは各固定受光点で、光源面サンプル＋power heuristicに加えて独立なcosine-BSDF方向サンプルを1本評価する。RIS候補のtargetにも光源側MIS重みを含め、BSDF側のMIS標本は変更しない。Cornell 64点×256 seedではNEE+BSDF MISとM=1 RIS+同じBSDF標本が各seedで最大L2差 `3.85e-16`。midpoint参照128²に対する相対RMSEは通常NEE 0.0208109、RIS M=8 0.00730295、RGB標本分散比は0.25251。実測の光源側可視性rayはNEE/M=1/M=8で12,381/12,381/12,707本、BSDF方向rayは各16,384本。M=8は光源候補評価を16,384から131,072へ増やす。

多灯条件として `many_lights.rt` の36面光源と50固定拡散点、128 seed、各光源32² midpoint参照でも同じM=1一致を確認。NEE+BSDF MISの相対RMSEは0.147919、RIS M=8は0.0721565、標本分散比は0.16370。実測の光源側可視性rayはNEE/M=1/M=8で5,667/5,667/6,127本、BSDF rayは各6,400本。M=8は候補を6,400から51,200個へ増やす。32²参照グリッドから同seedの64²へ上げるとRMSEはNEE 0.159973204→0.159977540、RIS M=8 0.070215480→0.070210924で僅かに変化した。midpoint参照は厳密解ではない。

## 候補数と費用の監査

候補数Mを1, 2, 4, 8, 16, 32, 64と変え、同じ受光点・seed数・参照格子で比較した。追加の高サンプル再測定ではCornellが64点×2048 seed、midpoint 128²、多灯が50点×1024 seed、36灯それぞれmidpoint 32²。M=1はNEEとseedごとに一致し、Mを増やすごとに候補評価数だけがM倍。実際の影rayはゼロtargetの候補を可視性判定前に捨てるため、Mに応じて少し増えた。

| シーン | seed | M | NEE分散に対するRIS分散 | 相対RMSE NEE → RIS | RIS候補評価 / NEE | 実測影ray NEE / RIS |
|---|---:|---:|---:|---:|---:|---:|
| Cornell | 2048 | 8 | 0.24141 | 0.006902 → 0.001921 | 8× | 99,082 / 101,664 |
| Cornell | 2048 | 64 | 0.14493 | 0.006902 → 0.001310 | 64× | 99,082 / 102,398 |
| 36灯 | 1024 | 8 | 0.17075 | 0.051167 → 0.023415 | 8× | 45,240 / 48,937 |
| 36灯 | 1024 | 64 | 0.06693 | 0.051167 → 0.018902 | 64× | 45,240 / 49,152 |

分散比は固定出力数あたりで、M=64ではCornellで約85.5%、36灯で約93.3%小さくなった。一方、候補生成・target評価は64倍である。影レイ数の削減だけを見て高速化とはいえない。M=8の等時間GPU比較は下節で同一seedの実測を行ったが、等候補評価数の画質比較はしていない。中点参照には有限格子誤差があり、RMSEには有限seedの揺れも含む。単回のCPU計時は方式ごとに独立・交互計時しておらず性能結論には使わない。

### GPU時間をそろえた M=8 RIS と NEE

固定sppでの分散低下が、候補評価費を含めた同時間でも残るかを確認した。RTX 4070 Ti / driver 621.47、64×64、深度4、NEE 16 spp と RIS M=8 の10 sppを比較。Cornell と36灯で seed 101〜112 を使い、各描画はresident 7回のGPU timestamp中央値。seedでNEE/RISの順序を入れ替え、各方式が先になるのは12 seed中6 seedずつ。画質は独立した2048 spp画像2枚 A/Bに対する線形RGB cross-MSE `mean((X-A)*(X-B))` で評価した。A/Bが独立・不偏なら真の画像への二乗誤差の不偏推定だが、有限参照と12 seedの揺れは残る。

| scene | GPU ms NEE → RIS | GPU時間比 RIS/NEE median [seed 5–95%] | wall ms NEE → RIS | wall時間比 RIS/NEE median [seed 5–95%] | normalized cross-MSE NEE → RIS | MSE比 RIS/NEE [paired bootstrap 95%] |
|---|---:|---:|---:|---:|---:|---:|
| Cornell | 0.26675 → 0.26880 | 1.011 [0.997, 1.025] | 0.34080 → 0.33365 | 0.973 [0.841, 1.179] | 0.01008 → 0.01479 | 1.468 [1.328, 1.620] |
| 36灯 | 0.29338 → 0.29184 | 0.995 [0.984, 1.005] | 0.36470 → 0.37060 | 0.993 [0.909, 1.106] | 0.02633 → 0.03731 | 1.417 [1.335, 1.506] |

この2 sceneではGPU時間がほぼ一致した一方、M=8 RISのcross-MSEは約42〜47%大きく、seed対応bootstrap区間も1を上回った。wall時間比のseed間5–95%範囲は広く、同期・読戻し込み時間の優劣はこの12 seedでは決められない。固定sppのRISが良く見える場合でも、候補評価時間のために出力sppが減ると利点が消える例である。M=8 10 sppは試したspp列のうちNEE 16 sppに最も近い条件で、厳密な時間一致ではない。結果は静的な2 sceneとこのspp範囲に限定し、他の光源配置・遮蔽・高sppへの外挿はしない。[交互順のCornell標本](measurements/restir-gpu-equal-time-paired-cornell.json)・[36灯標本](measurements/restir-gpu-equal-time-paired-many.json)。[10/12/14 spp sweep](measurements/restir-gpu-equal-time-cornell.json)・[36灯 sweep](measurements/restir-gpu-equal-time-many.json)。

再現:

```powershell
.venv/Scripts/python.exe tools/bench_restir_equal_time_pair.py --scene scenes/cornell.rt --nee-spp 16 --ris-spp 10 --ris-candidates 8 --reference-spp 2048 --seeds 12 --resident 7 --depth 4 --output docs/measurements/restir-gpu-equal-time-paired-cornell.json
.venv/Scripts/python.exe tools/bench_restir_equal_time_pair.py --scene scenes/many_lights.rt --nee-spp 16 --ris-spp 10 --ris-candidates 8 --reference-spp 2048 --seeds 12 --resident 7 --depth 4 --output docs/measurements/restir-gpu-equal-time-paired-many.json
```

## 一回の空間再利用

8×8の画素中央から得た拡散受光点で初期reservoirを独立に生成し、右隣の拡散点を一つ合流する。右が使えない場合は左を使い、両方なければ局所のみとする。各点の光源提案は同じ面積測度の一様分布。光源位置は固定し、現在の点で幾何項、BSDF、MISを再評価する。合流後の可視性は現在の点から調べる。

初期reservoirの重み和を S、代表のtargetを t、候補数を M とすると、補正重み W=S/(Mt)。近傍の代表 y を現在の点 q に移す重みは t_q(y) W M = t_q(y) S/t(y) となる。合流後は選んだ y を両方の元の点で評価し、targetが正である元の候補数の和 Z で正規化する。出力は合流重み和 × 積分項 × 可視性 / (Z t_q(y))。可視性を初期targetに含めていないため、支持判定にも含めない。光源変更・履歴・可視性の再利用は扱わない。

原論文 Algorithm 6 の支持領域に基づく正規化を参考にした。全候補数で一律に割ると、近傍の裏側から現在の表側に移る光が欠落して暗くなりうる。targetに極小の正値を加える比較では、元のtargetが小さい場合に移動重みが大きくなり、有限seedで外れ値や見かけの偏りが出た。既定値はfloor 0。任意の正値は診断用で、単位と場面の輝度に依存する。

| シーン | seed | 参照 | NEE RMSE | 初期RIS M=8 | 空間合流 | 空間 / NEE 分散 |
|---|---:|---|---:|---:|---:|---:|
| Cornell | 8192 | 128² | 0.004174 | 0.001529 | 0.001402 | 0.27405 |
| 36灯 | 4096 | 32²/灯 | 0.026017 | 0.010655 | 0.010834 | 0.14674 |

空間合流は各点に初期候補8個を生成した後、近傍代表の移動先と選択結果の移動元で追加のtarget評価を行う。近傍の初期候補は他の画素と共有するため、画像全体の生成数を単純に画素あたり16個とは数えない。選択後の可視性は最大1本、MISモードでは別にBSDF方向1本。正規化の数学的条件と有限標本の誤差は異なる。表は固定シーンでのCPU比較で、GPU時間や動的場面への適用は未検証。

再現は既存コマンドのseedを8192または4096にし、末尾に `mis 0` を指定する。例えば `build-agility/rt_restir_di_cpu_probe.exe scenes/cornell.rt 8192 128 8 mis 0`。正のfloorは末尾の数値で指定できる。

## DXR 初期 RIS

`rt_dxr --ris-candidates M` は通常の inline surface 経路で、各拡散・粗面頂点の直接光候補を M 個生成する。光源選択は一様。未遮蔽の MIS 済み寄与（経路重みと提案補正を含む）の輝度を重みにし、選択後に重み和 / (M × 選択重み) を掛けて現在点の可視性を調べる。BSDF 側の MIS は既存経路を使う。候補を増やすと影レイが発生する画素も変わる。M=1 は既存出力と全成分一致した。

対象は 1〜64 候補の単一パスで、GPU の空間・時間再利用は未実装。影の間引き、履歴、volume、特殊化、非一様光源選択などとの併用は拒否する。永続的なリザーババッファは追加しない。レジスタ使用量は未測定。

RTX 4070 Ti、ドライバー 621.47、64×64、深度4、16 spp、6 seed。静的な統計無効シェーダー、常駐7回のGPU timestamp中央値。MSE は独立した2048 spp参照2枚との誤差積の平均。参照ノイズ推定は Cornell 0.000106、多灯 0.000272。

| シーン | M | GPU ms | 同期・読戻し込み wall ms | MSE |
|---|---:|---:|---:|---:|
| Cornell | 0 | 0.2652 | 0.3927 | 0.021646 |
| Cornell | 4 | 0.3466 | 0.4813 | 0.021503 |
| Cornell | 8 | 0.4234 | 0.5726 | 0.021483 |
| 36灯 | 0 | 0.2929 | 0.4396 | 0.071658 |
| 36灯 | 4 | 0.3773 | 0.5123 | 0.065558 |
| 36灯 | 8 | 0.4577 | 0.6015 | 0.064556 |

M=0 は通常 NEE。M=8 の 8/10/12/16 spp を線形補間した旧推定では、NEE 16 spp 時間に合わせた MSE は Cornell 0.03200、36灯 0.09886だった。これは実測同時間画像ではなく、上の12 seed交互順ペア測定に置き換えて読む。wall は常駐コマンド記録・同期・読戻しを含み、初期化、AS 構築、PSO 作成を含まない。候補評価が増える一方、別の画質・光源配置では結果が変わり得る。

```powershell
cmake --build build-agility --target rt_dxr -j 8
.venv/Scripts/python.exe tools/bench_restir_gpu.py --scene scenes/cornell.rt --seeds 6 --ris-spp 8,10,12,16
```

生データは [Cornell](measurements/restir-gpu-cornell.json)、[36灯](measurements/restir-gpu-many.json)。

## DXR の一回の空間合流

`--spatial-ris M` は 1 spp、通常 inline surface、静的統計無効モードで動く。第1パスは通常の RIS 描画を行い、一次拡散面の位置、法線、材質、代表光源点、重み和、選択target、可視性込みの局所寄与を記録する。第2パスは右隣、使えなければ左隣を検査する。同一材質、法線内積 > 0.9、位置距離 < 0.5 を条件とする。合流時に現在点でtargetを再評価し、選択結果を元の点で評価して支持候補数を正規化に使う。局所代表を選んだ場合は既存の影判定を使い、隣接代表を選んだ場合は現在点から影を追跡する。一次面以外の経路は局所RISのままとする。

記録は96 bytes/画素、64×64で393,216 bytes。第1パスにも局所影レイがあるため、この実装は影レイ数を常に1本に抑える設計ではない。履歴再利用、動的光源、複数近傍、粗面での空間合流は未実装。幅1画素で近傍がない場面は局所RISと画像の全バイトが一致した。

RTX 4070 Ti、64×64、1 spp、深度4、24 seed、M=8、2048 sppの独立参照2枚。GPU時間は常駐7回の中央値をseed間で集計した。MSEは参照との誤差積。2パス合計と合流単独のtimestampを記録した。

| シーン | 方式 | GPU ms | 合流 ms | MSE |
|---|---|---:|---:|---:|
| Cornell | NEE | 0.02355 | 0 | 0.32656 |
| Cornell | 局所RIS | 0.03379 | 0 | 0.32391 |
| Cornell | 空間RIS | 0.04506 | 0.00512 | 0.32377 |
| 36灯 | NEE | 0.02560 | 0 | 1.00470 |
| 36灯 | 局所RIS | 0.03686 | 0 | 0.89212 |
| 36灯 | 空間RIS | 0.04813 | 0.00512 | 0.88596 |

空間RISの固定sppでのMSE改善は局所RISに対して小さく、追加パスの費用がある。画素間相関と参照ノイズがあり、この結果から不偏性や等時間優位を断定しない。生データにはseedごとの値、同期・読戻し込み時間、分散補正した平均差の二乗推定も含む。有限標本では後者は負にもなる。

```powershell
build-agility/rt_dxr.exe scenes/cornell.rt out/spatial.pfm 1 123 4 --no-stats --static-no-stats --spatial-ris 8
.venv/Scripts/python.exe tools/bench_spatial_ris_gpu.py --scene scenes/cornell.rt --seeds 24
```

[Cornell 生データ](measurements/restir-spatial-cornell.json)・[36灯生データ](measurements/restir-spatial-many.json)。

## DXR の二フレーム時間合流

`--temporal-ris M shift` は静的なシーンと光源、1 spp の一次拡散面を対象とする。前カメラを右方向へ shift 移し、独立 seed で一次面の代表だけを生成する。履歴生成では影レイと後続経路を省く。履歴と現フレームは別の UAV に直接書き込み、コピーは行わない。現在点を前カメラへ投影して最近傍画素を読み、材質、法線内積 > 0.9、位置距離 < 0.5 を検査する。primitive の一致は未検査。合流は現在点で target と可視性を再評価する。履歴は毎回独立に生成し、再帰的には蓄積しない。

RTX 4070 Ti、64×64、深度4、M=8、shift=0.18、24 seed。GPU時間は履歴生成、現フレーム、合流を含む常駐7回の中央値。MSEは独立2048 spp参照2枚との誤差積。

| シーン | 局所RIS GPU ms / MSE | 時間合流 GPU ms / MSE | 合流 ms |
|---|---:|---:|---:|
| Cornell | 0.033792 / 0.323913 | 0.057344 / 0.323790 | 0.005120 |
| 36灯 | 0.036864 / 0.892122 | 0.060416 / 0.886627 | 0.006144 |

履歴採用数は平均で Cornell 3601、36灯2897。現在用と履歴用に各393,216 bytesを確保する。画質差は小さく、履歴生成費が増える。動的物体、光源変更、粗面、複数フレームの累積、等時間優位は未検証。全履歴を画面外へ移す試験では局所RISとの差は最大約6e-8だった。

```powershell
build-agility/rt_dxr.exe scenes/cornell.rt out/temporal.pfm 1 123 4 --no-stats --static-no-stats --temporal-ris 8 0.18
.venv/Scripts/python.exe tools/bench_spatial_ris_gpu.py --scene scenes/cornell.rt --seeds 24 --temporal-shift 0.18
```

[Cornell 生データ](measurements/restir-temporal-cornell.json)・[36灯生データ](measurements/restir-temporal-many.json)。

## DXR 時間合流での光源強度変更

`--previous-light-scale S --previous-light-index I` は前フレームの面光源 I の材質色を S 倍する。同じ材質を共有する光源も変わる。現在フレームは元の強度を使う。前フレームの候補選択には変更後の材質を使い、保存した target と重み和を合流に渡す。正の有限倍率では光源の支持が保存される。S=0 では支持が変わるため、全履歴を棄却して局所 RIS へ戻す。光源の位置・面積・形状は固定。変形、光源の追加削除、複数フレーム蓄積は未対応。

RTX 4070 Ti、36灯、64²、深度4、M=8、カメラ移動0.18、光源指数6、24 seed。独立2048 spp参照2枚。GPU時間は履歴生成と合流込み、常駐7回の中央値。下表は早期棄却を追加する前の測定。

| 方式 / 前光源倍率 | MSE | GPU ms | 履歴採用平均 |
|---|---:|---:|---:|
| 局所 RIS | 0.892698 | 0.036864 | 0 |
| 1 | 0.887198 | 0.060416 | 2896.6 |
| 0.1 | 0.890345 | 0.060416 | 2896.6 |
| 10 | 0.890914 | 0.060416 | 2896.6 |
| 0 | 0.892698 | 0.056320 | 0 |

倍率0は履歴を画面外にした同一シェーダーと画像全バイト一致。倍率1は従来の静的経路と一致した。有限 seed のバイアス二乗推定は負にもなり、不偏性の証明には使えない。この場面では履歴生成費を回収できなかった。

```powershell
build-agility/rt_dxr.exe scenes/many_lights.rt out/dynamic.pfm 1 123 4 --no-stats --static-no-stats --temporal-ris 8 0.18 --previous-light-scale 0.1 --previous-light-index 6
.venv/Scripts/python.exe tools/bench_dynamic_ris_gpu.py --seeds 24 --resident 7 --output docs/measurements/restir-dynamic-lights.json
```

[生データ](measurements/restir-dynamic-lights.json)

### 支持が変わる場合の早期棄却

倍率0では履歴が全て棄却されるため、現在は履歴生成 dispatch と前フレーム材質の転送を省く。合流側の棄却カウントは維持する。親コミット `65d5dd4` の実行ファイルと比較し、36灯、12 seed、常駐15回で画像は全バイト一致した。GPU 中央値は0.055296→0.043008 ms（22.2%短縮）、同期込みは0.19165→0.1664 ms（13.2%短縮）。履歴が有効な場合の処理は変更していない。

```powershell
.venv/Scripts/python.exe tools/bench_ris_rejection.py --baseline <parent-build>/rt_dxr.exe --seeds 12 --resident 15 --output docs/measurements/restir-early-rejection.json
```

[比較生データ](measurements/restir-early-rejection.json)

### 前フレーム光源形状が変わったときの履歴無効化

`--previous-light-geometry-changed` は、呼び出し側が前フレームから光源形状が変わったと判定した場合に全 temporal reservoir を棄却する。変更光源だけの標本を捨てても、reservoir の候補選択確率と重み和には他候補を含むため、保存された正規化量をそのまま現シーンへ持ち込めない。現実装は旧光源形状の再構築やサンプル写像を行わず、前フレーム履歴生成 dispatch を省いて局所 RIS へ戻す。これは保守的な明示リセットで、移動光源履歴の再利用には当たらない。

RTX 4070 Ti、36灯、64²、深度4、M=8、カメラ shift=0.18、seed 731〜742、各15 resident draw。基準は前カメラを画面外へ置いた同一 temporal shader で、履歴採用は両方式とも0。全12 seedで PFM ファイルがバイト単位で一致し、履歴棄却は平均3182.7画素だった。基準では履歴用 393,216 bytes を確保するが、reset はこの buffer を確保せず現在記録へ alias する。GPU 中央値は0.049152 msから0.043520 ms。seedごとの paired mean 差（reset − 基準）は −0.005803 ms、bootstrap 95%区間 [−0.006059, −0.005547]。wall 中央値は0.1592 msから0.1747 msへ増え、paired mean 差は +0.01230 ms、95%区間 [−0.00036, +0.02458]。wall 時間の改善は確認できない。これは reset branch と履歴なし基準の比較で、実際に移動した光源での画質評価ではない。

```powershell
build-agility/rt_dxr.exe scenes/many_lights.rt out/light-geometry-reset.pfm 1 123 4 --no-stats --static-no-stats --temporal-ris 8 0.18 --previous-light-geometry-changed
.venv/Scripts/python.exe tools/bench_light_geometry_reset.py --seeds 12 --resident 15 --output docs/measurements/restir-light-geometry-reset.json
```

[比較生データ](measurements/restir-light-geometry-reset.json)。次は前フレーム AS 上の実移動光源を作り、移動量・画面位置・遮蔽変化ごとの reset と旧履歴再利用を比較する。移動光源の履歴を再利用する場合は、旧形状の proposal PDF と target、sample mapping、可視性を使った補正が別途必要。

## DXR 時間合流での移動球

`--previous-sphere-shift DX` は前フレームの最初の拡散球を世界 X 方向へ DX 移す。前フレーム専用の球データと BLAS/TLAS を作り、履歴生成時だけ切り替える。現在の球上の受光点は移動対応がないため履歴を棄却する。静止面も再投影先の primitive ID、材質、法線、距離を照合し、選択した光源の可視性は現在のシーンで調べ直す。一般の変形や物体モーションベクトルには未対応。

RTX 4070 Ti、64²、1 spp、M=8、カメラ移動0.18、24 seed。独立2048 spp参照2枚に対する MSE と常駐7回の GPU 時間を比較した。移動球上の棄却数と primitive 不一致は中央値。

| 場面 / 方式 | MSE | GPU ms | 移動球棄却 | primitive 不一致 |
|---|---:|---:|---:|---:|
| Cornell 局所 | 0.329350 | 0.033792 | 0 | 0 |
| Cornell 静的履歴 | 0.329187 | 0.057344 | 0 | 102.5 |
| Cornell +0.7 | 0.329198 | 0.057344 | 356 | 224 |
| Cornell −0.7 | 0.329197 | 0.057344 | 356 | 172 |
| 36灯 局所 | 0.938839 | 0.036864 | 0 | 0 |
| 36灯 静的履歴 | 0.933281 | 0.060416 | 0 | 138 |
| 36灯 +0.7 | 0.933319 | 0.060416 | 12 | 143 |
| 36灯 −0.7 | 0.933317 | 0.060416 | 12 | 144 |

前フレーム AS の結果領域は Cornell 3328 bytes、36灯4992 bytes。GPU 構築区間は Cornell 約0.070〜0.073 ms、36灯約0.086〜0.087 ms。primitive 不一致にはインスタンス不一致も含む。scratch、入力転送、CPU 準備は容量・時間に含めていない。dispatch 時間は AS 構築を除く。有限 seed の差から不偏性や等時間優位は断定できない。移動0は静的履歴と画像一致を検査した。

```powershell
build-agility/rt_dxr.exe scenes/cornell.rt out/moving.pfm 1 123 4 --no-stats --static-no-stats --temporal-ris 8 0.18 --previous-sphere-shift 0.7
.venv/Scripts/python.exe tools/bench_moving_ris_gpu.py --scene scenes/cornell.rt --seeds 24 --resident 7 --output docs/measurements/restir-moving-cornell.json
.venv/Scripts/python.exe tools/bench_moving_ris_gpu.py --scene scenes/many_lights.rt --seeds 24 --resident 7 --output docs/measurements/restir-moving-many.json
```

[Cornell 生データ](measurements/restir-moving-cornell.json)・[36灯生データ](measurements/restir-moving-many.json)

### 平行移動する球の再投影

`--reproject-moving-sphere` は `--previous-sphere-shift DX` で移動した球の現在点を X に DX だけ写し、前カメラへ投影する。平行移動では法線と面積が変わらない。対応する instance/primitive、材質、法線、位置を確認し、現在点で光源 target と可視性を再評価する。既定では移動球の履歴を棄却する。回転・変形・光源移動の対応は未実装。

24 seed、1 spp、M=8、RTX 4070 Ti。差は再投影 MSE から移動球棄却 MSE を引いた値。参照は独立2048 spp画像2枚。

| 場面 / 前球の移動 | 移動球の採用中央値 | MSE 差 | seed 対応95%区間 | GPU ms 棄却 / 再投影 |
|---|---:|---:|---|---:|
| Cornell +0.7 | 174 | +0.0000972 | [0.0000837, 0.0001114] | 0.057344 / 0.057344 |
| Cornell −0.7 | 109 | +0.0000109 | [0.0000060, 0.0000155] | 0.057344 / 0.057344 |
| 36灯 +0.7 | 4 | −0.0000091 | [−0.0000150, −0.0000037] | 0.060416 / 0.060416 |
| 36灯 −0.7 | 5 | −0.0000109 | [−0.0000182, −0.0000039] | 0.060416 / 0.060416 |

場面によって小さな差の符号が変わる。区間は共通参照を固定した seed 再標本化の目安。位置の対応だけで画質改善を保証できないため既定は棄却のまま。前フレーム AS 構築費は上の測定に別記。

さらに常駐31回で GPU timestamp を取り直した。seed 対応で再投影から棄却を引いた差は、Cornell +0.7 が +0.0000549 ms（95% bootstrap −0.0000878〜+0.0002006）、−0.7 が +0.0000661 ms（−0.0001129〜+0.0002347）。36灯 +0.7 は −0.0000332 ms（−0.0002266〜+0.0001549）、−0.7 は +0.0000425 ms（−0.0000830〜+0.0001695）。全て0を含むため GPU 時間の差は測定ノイズから区別できない。同期込み時間も区間が0を含む。

```powershell
.venv/Scripts/python.exe tools/bench_moving_ris_gpu.py --reprojection --scene scenes/cornell.rt --seeds 24 --resident 7 --output docs/measurements/restir-reproject-cornell.json
.venv/Scripts/python.exe tools/bench_moving_ris_gpu.py --reprojection --scene scenes/many_lights.rt --seeds 24 --resident 7 --output docs/measurements/restir-reproject-many.json
```

[Cornell](measurements/restir-reproject-cornell.json)・[36灯](measurements/restir-reproject-many.json)

[Cornell 時間反復](measurements/restir-reproject-timing-cornell.json)・[36灯 時間反復](measurements/restir-reproject-timing-many.json)

## 局所 RIS の同一目標画質比較

通常 NEE の8、32、64 sppを目標に、局所 RIS の候補数4、8、16、32と1〜64 sppを測定した。6 seed の対応する MSE 差を4000回再標本化し、95%区間上端が0以下の実測点から GPU 時間最小の点を選ぶ。独立2048 spp参照2枚を使用。区間は参照を固定した探索用の目安で、多重比較は補正していない。

| 場面 | NEE 目標 spp | NEE GPU ms | M=4 の選択 spp / GPU ms | M=32 の選択 spp / GPU ms |
|---|---:|---:|---:|---:|
| Cornell | 8 | 0.136704 | 8 / 0.178176 | 8 / 0.459776 |
| Cornell | 32 | 0.524368 | 32 / 0.691712 | 32 / 1.819650 |
| Cornell | 64 | 1.047550 | 64 / 1.374205 | 64 / 3.892735 |
| 36灯 | 8 | 0.152064 | 8 / 0.193536 | 8 / 0.483328 |
| 36灯 | 32 | 0.579072 | 32 / 0.747520 | 32 / 1.916415 |
| 36灯 | 64 | 1.147395 | 64 / 1.482240 | 64 / 3.984895 |

RTX 4070 Ti、64²、深度4、常駐7回の中央値。M=8、16も選択 spp は目標と同じで、GPU 時間短縮は確認できなかった。候補を増やして直接光の誤差が減っても、一次レイなどを含む画像全体では spp を半減できなかった。同期・読戻し込み時間と全測定点は生データに記録。中間 spp、時間方向・空間方向の再利用を含む等時間最適値は未確定。

```powershell
.venv/Scripts/python.exe tools/bench_ris_equal_quality.py --output docs/measurements/restir-equal-quality.json
```

[測定点と区間](measurements/restir-equal-quality.json)

### 36灯の Light Tree 基準

同じ参照と seed で Light Tree NEE を別走行し、記録済みの局所 RIS と比較した。GPU 時間は別走行の中央値で、同時に交互測定した時間ではない。Tree の構築と初期化は常駐時間に含まない。

| Tree 目標 spp | Tree GPU ms | M=4 の支持あり spp / GPU ms | M=32 の支持あり spp / GPU ms |
|---:|---:|---:|---:|
| 8 | 0.204288 | 16 / 0.378368 | 16 / 0.960512 |
| 32 | 0.761856 | 64 / 1.482240 | 64 / 3.984895 |
| 64 | 1.509885 | 64まで該当なし | 64まで該当なし |

Tree はこの36灯場面で有力な比較基準になった。候補数8、16も64 spp目標には測定範囲で届かなかった。64 spp超の RIS は未測定。

```powershell
.venv/Scripts/python.exe tools/bench_ris_tree_baseline.py --ris-data docs/measurements/restir-equal-quality.json --output docs/measurements/restir-tree-quality.json
```

[Tree 基準の測定点と比較](measurements/restir-tree-quality.json)

## 二フレームの時間再利用

`--temporal [camera_shift]` は前カメラを右方向へ指定距離だけ移し、8×8の履歴点を生成する。現在の受光点を前カメラへ投影し、画面内、再投影位置での交差位置と primitive の一致、近傍履歴点の primitive 一致・法線内積 > 0.9・位置距離 < 0.6 を検査する。再投影位置の検査には追加の交差レイを使う。履歴代表を現在点で再評価し、空間合流と同じ支持領域の正規化を適用する。可視性は現在点から再追跡する。履歴不一致では局所RISへ戻す。

`--moving-occluder` は前フレームの最初の拡散球をカメラ右方向へ0.7移動し、前シーンのBVHを再構築する。光源は固定する。球上の移動点は厳しい位置一致検査で棄却する。動く光源の標本対応、物体のモーションベクトル、複数フレームの再帰履歴は未対応。

4096 seed、M=8、カメラ移動0.18、前フレームの球移動あり、MISありのCPU結果。

| シーン | 履歴採用 / 棄却 | 局所RIS分散 | 時間合流分散 | 局所RMSE → 時間RMSE |
|---|---:|---:|---:|---:|
| Cornell | 38 / 26 | 0.00071664 | 0.00065298 | 0.0020763 → 0.0019517 |
| 36灯 | 36 / 14 | 0.0206498 | 0.0149372 | 0.0108139 → 0.0100138 |

Cornellでは再投影検査56本。静止カメラ・静止球の8192 seedでは64点全て採用し、分散は0.00071883から0.00056032になった。分散は有限標本、RMSEは有限seed平均と有限midpoint参照との差である。共有履歴により画素間の誤差は相関しうる。履歴生成と追加の検査費を含む等時間比較は未実施。

```powershell
build-agility/rt_restir_di_cpu_probe.exe scenes/cornell.rt 4096 64 8 mis 0 --temporal 0.18 --moving-occluder
build-agility/rt_restir_di_cpu_probe.exe scenes/many_lights.rt 4096 64 8 mis 0 --temporal 0.18 --moving-occluder
```

参考 [Bitterli ほか、ReSTIR 原論文](https://cs.dartmouth.edu/~wjarosz/publications/bitterli20spatiotemporal.pdf)。

初回の `mis` 実装では、BSDF方向が発光面の裏側から当たった寄与まで加算していた。Cornellで参照平均輝度0.1152に対し推定平均0.3268、相対RMSE 7.06と明確に破綻した。既存 `trace` と同じ `dot(lightNormal, -rayDirection)>0` の片面発光判定を加えると上記の値へ戻った。この反例は、MISのpdfだけを一致させても、光源の片面性と支持領域が揃わなければ推定量が異なることを示す。

再現:

```powershell
cmake --build build-agility --target rt_restir_di_cpu_probe -j 8
build-agility/rt_restir_di_cpu_probe.exe scenes/cornell.rt 256 256 8
build-agility/rt_restir_di_cpu_probe.exe scenes/cornell.rt 256 128 8 mis
build-agility/rt_restir_di_cpu_probe.exe scenes/many_lights.rt 128 32 8 mis
```

参考資料は公開論文のみを見ており、外部実装コード・バイナリを取り込んでいない。ReSTIR の次は候補 PDF、target のゼロ支持、発光形状、可視性と既存 MIS の取り扱いを独立に監査し、seed と光源配置を増やして CPU 基準の安定性を確かめる。DXR 化はその後に判断する。Ray Cone は checker 限定の接続と画質比較が済んでおり、次段は汎用 UV / texture を追加する前に、checker の sampler/addressing と cone footprint の適用範囲を広げる価値があるか判断する。

## 全候補の target がゼロになる場合

`scenes/ris-zero-target.rt` は上向き法線の diffuse receiver と、法線の裏側に置いた唯一の area emitter だけを持つ。どの候補も受光側 cosine が0以下なので、全候補の integrand と luminance target は0になる。56受光点、128 seed、M=8、各光源64² midpoint参照で light-only と MIS を実行した。NEE、RIS M=1、RIS M=8、空間再利用は全て有限な0を返し、相対RMSE・平均輝度・標本分散も0。target=0 の候補は reservoir weight も0で選ばれず、可視性判定を呼ばないため、実測 shadow ray は各方式0本だった。MIS は各方式で cosine-BSDF ray を7,168本試行したが、発光面に寄与しない。

診断用に空間再利用の target floor を `1e-6` にしても、integrand が0なので出力は0のまま。これは全支持ゼロという極端例の確認であり、極小だが正の寄与、PDF underflow、遮蔽の切替や履歴再利用で支持が変わるケースは別に検証が必要。

```powershell
build-agility/rt_restir_di_cpu_probe.exe scenes/ris-zero-target.rt 128 64 8 light-only
build-agility/rt_restir_di_cpu_probe.exe scenes/ris-zero-target.rt 128 64 8 mis
build-agility/rt_restir_di_cpu_probe.exe scenes/ris-zero-target.rt 128 64 8 light-only 1e-6
```

[結果と実測レイ数](measurements/restir-zero-target.json)。通常の Cornell / 36灯での候補数別実測は [M=8/64 のレイ数（light-only）](measurements/restir-shadow-counts.json)・[MIS](measurements/restir-shadow-counts-mis.json) に保存した。以前の出力欄 `shadow_rays_per_method` は出力件数を固定表示していたため削除し、実際に呼ばれた visibility query を方式別に集計するよう修正した。

## 極小だが正の target と target floor

`scenes/ris-tiny-positive.rt` は Cornell の形状を保ち、唯一の光源 radiance を 12 から `1.2e-120` に縮小した。64受光点、2048 seed、M=8、MIS、64² midpoint参照で比較する。floor=0 では通常強度の Cornell と relative RMSE / variance ratio / support count が同一で、全て有限だった。target の絶対値が約1e-122でも、この double precision probe では RIS の比 `f/target` が安定していた。

空間再利用の floor を `1e-124`（参照平均輝度の約0.87%）にすると、support evaluation は101,856から131,072へ増え、空間RIS RMSEは0.003539から0.004998、分散比は0.2763から0.3237になった。floor `1e-110` は参照平均輝度の約8.7e11倍で、全131,072候補を支持ありと数え、RMSE 0.007632、分散比1.0266となった。有限seedのこの場面では局所NEEより分散が大きい。正のfloorで支持を広げても、有限標本で得とは限らない。

```powershell
build-agility/rt_restir_di_cpu_probe.exe scenes/ris-tiny-positive.rt 2048 64 8 mis 0
build-agility/rt_restir_di_cpu_probe.exe scenes/ris-tiny-positive.rt 2048 64 8 mis 1e-124
build-agility/rt_restir_di_cpu_probe.exe scenes/ris-tiny-positive.rt 2048 64 8 mis 1e-110
```

[通常強度と3 floor 条件の生データ](measurements/restir-tiny-positive-floor.json)。この結果は double precision CPU probe と固定 Cornell 構成に限られ、GPUの単精度、別の輝度域、極小正値の下限保証にはならない。

空間再利用で「現在点で正target」と「近傍点で正target」を別々に数える診断カウンタも追加した。前者は近傍から持ち込んだ代表を現在点で再評価したときの正target数、後者は最終代表を近傍点で再評価したときの正target数で、後者が正の場合だけ近傍reservoirの個数を正規化へ加える。床値を使うと、寄与がゼロでも target=max(luminance, floor) が正になるため、このカウンタは物理的な寄与の有無ではなく target 支持を表す。

固定 seed の CPU double probe では、Cornell 2048受光点×64 seed×M=8で、近傍再評価99,648件中91,985件が現在点で正target、最終代表の近傍評価101,856件中92,266件が近傍点で正targetだった。36灯・1024×32×M=8では、それぞれ45,389/48,988件、46,622/49,007件。tiny-positiveでfloor=1e-124または1e-110にすると各131,072件全てが正targetとなり、floor=0ではCornellと同じ支持数だった。全候補target=0のシーンでは各カウンタ0で、空間再利用の候補評価自体が発生しなかった。これらは一つのseed列でのCPU診断数で、時間短縮や誤差改善を示す値ではない。

[空間再利用の支持カウンタ](measurements/restir-support-counts.json)

## DXR FP32 での radiance scale

CPU double probe の tiny-light (`1.2e-120`) は、DXR の `GMaterial.color` が float へ詰め替えられる段階で0となり、M=8のGPU画像は全成分0だった。これは target floor の検証ではなく、CPU double の正の寄与がGPUの材料値へ保持される保証がないことを示す。

FP32で通常に表現できる `1.2e-30` では、64×64、64 spp、seed 17、深度4、RTX 4070 Ti / driver 621.47 で通常強度画像を1e-31倍した結果と比較した。M=1は rescale 後 relative RMSE 5.66e-7、M=8は7.15e-7。差はこの1回の有限標本GPU比較であり、時間優位の測定ではない。spatial target floor 自体は DXR 経路に未接続なので、CPU floor 実験のGPU再現ではない。

```powershell
build-agility/rt_dxr.exe scenes/cornell.rt out/normal.pfm 64 17 4 --no-stats --static-no-stats --ris-candidates 8
build-agility/rt_dxr.exe scenes/ris-small-fp32.rt out/small.pfm 64 17 4 --no-stats --static-no-stats --ris-candidates 8
build-agility/rt_dxr.exe scenes/ris-tiny-positive.rt out/tiny.pfm 64 17 4 --no-stats --static-no-stats --ris-candidates 8
```

[GPU 条件と画像差](measurements/restir-scale-gpu.json)。
