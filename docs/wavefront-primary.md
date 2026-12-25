# DXR wavefront 一次レイ分割プローブ

Issue #14 の最初の実装段階として、一次レイの生成と交差を別々の compute dispatch に分けた。これは完全な path tracer ではなく、一次ヒットの view-facing normal と粗さを出す AOV プローブである。現行 inline shader の `--probe 5` と同じ画素中央のレイ、同じ `intersect()`、同じ AOV 計算を使い、分割の費用を切り分ける。

## 実装

`--wavefront-primary` は次の2段を実行する。

1. 画素ごとにカメラレイを作り、`originMin` と `directionMax` の float4 2個（32 byte）で UAV に保存。
2. UAV barrier 後にそのレイを読み、DXR inline RayQuery で交差し、法線と粗さを出力。

全画素に1レイずつある固定容量配列で、終端レイの圧縮はしない。画素番号から出力先を直接決めるためID配列も不要。材料別キュー、間接レイ、影レイ、経路状態、キュー overflow はまだ扱わない。

`--wavefront-compact` はhitだけを密なqueueへ詰め、3段目のshade consumerがqueueを読み、AOVを元の画素へscatterする。queue recordはpixel IDとAOV 4値を5個の32-bit word（20 byte）で保持する。生成段がhit countを0にし、UAV barrier後、交差段がhitごとに `InterlockedAdd` で位置を予約してrecordを書き、missは出力を0にする。consumerはqueue countまで処理するが、indirect dispatchは使わず最大画素数分をlaunchして残りをguardで抜ける。queue容量も最悪時の全画素数で固定するため、有効要素が減っても確保メモリは減らない。

## RTX 4070 Ti の比較

Windows x64、RTX 4070 Ti、NVIDIA driver 621.47、Release、512²、1 ray/pixel、3 scene × 3 seed。各方式31回 resident dispatch の中央値を使い、seedごとに実行順をシャッフルした。GPU timestamp は全dispatchを含む描画範囲。AS構築、PSO生成、readback、PFM保存は除外。inline は `--no-stats --probe 5`、staged は `--wavefront-primary`、compactは `--wavefront-compact`。全方式のPFMをseedごとに比較した。比較マトリクス全体を取り直し、queue consumerを含む3段の最終実装を記録した。

| scene | inline ms | staged ms | compact 3段 ms | inline / compact |
|---|---:|---:|---:|---:|
| Cornell | 0.03379 | 0.07782 | 0.06861 | 0.492 |
| many lights | 0.03072 | 0.07680 | 0.06656 | 0.462 |
| specular | 0.03584 | 0.07987 | 0.06963 | 0.515 |

9組のinline/staged比中央値は 0.434 で、2段版はinlineの約2.30倍のdispatch時間だった。compact 3段版の中央値は 0.06861 ms、inline/compact比中央値は 0.492（compact版が約2.03倍の時間）。hit数はCornell 262144/262144、many lights 220310/262144、specular 262144/262144。PFMは全9 seedで両staged版とも全成分一致（最大絶対差0、RMS 0）。512²ではray buffer 8 MiBに加え、20 byte/画素のworst-case queue 5 MiBを確保する。many lightsでmiss約16%を除外しても、追加queue書き込み・barrier・consumer dispatchが回収できず、compact版は2段版より遅かった。consumerはN/64 thread groupsをlaunchしてcount以降がreturnする方式で、indirect dispatchの効果は未測定。これは一次AOVのみなので、path tracing全体への結論ではない。

## 鏡面・拡散の二次レイをcompact queueで処理する

`--wavefront-bounce` は中心カメラrayを生成し、一次交差後にmirrorかdiffuseのhitだけをsecondary ray queueへ入れ、3段目で二次交差を実行してAOVの二次hit距離を戻す。mirrorは反射方向、diffuseは `hash(pixel ^ hash(seed))` で決めるcosine sampleを使う。probe 8参照も同じ決定的なdiffuse sampleを1 bounceだけ飛ばす。queue recordはpixel IDとray origin/directionの7個の32-bit word（28 byte）。ガラス・rough材質の散乱、radiance throughput、次bounceはまだ扱わない。

| scene | inline probe 8 ms | wavefront bounce ms | inline / wavefront | queue / 262144 |
|---|---:|---:|---:|---:|
| Cornell | 0.06861 | 0.10547 | 0.650 | 257944 |
| many lights | 0.05402 | 0.08870 | 0.609 | 203644 |
| specular | 0.06758 | 0.10547 | 0.641 | 232293 |

RTX 4070 Ti、driver 621.47、512²、1 sample、深度2、3 scene × 3 seed、各31 resident timestamp標本。inline `--no-stats --probe 8` とwavefront `--wavefront-bounce` を比較し、GPU時間はray generation、primary intersection/classification、secondary queueの交差とscatterを含む。二次rayの `t <= 2e-5` は両経路で自己交差としてhit距離に数えない。9組の速度比中央値は0.641（wavefront側が約1.56倍の時間）。queue比率はCornell 98.4%、many lights 77.7%、specular 88.6%。worst-case queueは7 MiB。連続な一次AOV成分の最大絶対差は1.91e-6、RMS最大1.31e-7。secondary hit/miss分類は全 2,359,296 sample中21件（8.90e-6）異なり、双方hitの二次距離の最大差は5.70e-4。接線付近では交点計算の有限精度差が離散的なhit/miss差へ現れるため、分類率と共通hit距離を分けて記録した。測定対象は二次hit距離probeで、radianceや画質のpath-tracing比較ではない。[全resident標本](measurements/wavefront-bounce.json)

この測定は wavefront path tracing 全体を否定しない。ガラス・rough散乱、radiance throughput、次bounce以降のqueue state、影レイ、材質別分類は未実装・未測定。次は複数bounce・材質別queue・間接dispatchを含め、分岐削減がqueueと同期費用を回収する条件を調べる。

再現:

~~~powershell
cmake --build build --target rt_dxr -j 8
.venv\Scripts\python.exe tools\bench_wavefront_primary.py
python tools\bench_wavefront_bounce.py
~~~

[全9組の resident 標本、PSO値、ray buffer容量](measurements/wavefront-primary.json)
[鏡面二次レイの全9組の resident 標本](measurements/wavefront-bounce.json)

## throughput と RNG state を queue に載せた一 bounce emission probe

`--wavefront-transport` は mirror または diffuse の一次hitから二次rayを生成し、二次hitが light 材質なら `primaryMaterial.color * light.color` を画素へ返す。inline `--probe 9` も同じ決定的sample・交差・寄与を計算する。これは「終端 emitter へ到達した経路の寄与」だけを見る二 bounce 診断で、直接照明、MIS、ガラス/rough散乱、追加bounce、unbiasedな全path transportは含まない。queueは pixel ID、origin/direction、throughput、次の継続用 RNG state を11個の32-bit word（44 B）で保持する。現状1 bounceのため保存したRNG stateは次段では消費しない。

RTX 4070 Ti / driver 621.47、Release、512²、1 sample、深度2、Cornell・many_lights・specular × 3 seed、各mode31 resident timestamp標本。GPU timestampはprimary generate/intersect、queue append、secondary intersect/scatterを含み、AS構築、PSO、readback、ファイル保存を除く。inlineは `--no-stats --probe 9`、stagedは `--wavefront-transport`。全9組でRGBとsecondary hit/miss maskが一致し、RGB最大絶対差とRMS、共通hit距離差は0だった。

| scene | inline ms | atomic append ms | grouped append ms | queue / 262144 |
|---|---:|---:|---:|---:|
| Cornell | 0.06861 | 0.11469 | 0.11366 | 257944 |
| many lights | 0.05530 | 0.09318 | 0.09318 | 203644 |
| specular | 0.06758 | 0.11469 | 0.11366 | 232293 |

9組のinline / atomic append速度比中央値は0.598。この workload ではwavefrontが約1.67倍の時間だった。44 B recordのworst-case queueは512²で11 MiB。many_lightsでは約22.3%のpixelがqueueに入らないが、append・barrier・全pixel上限でlaunchするshade dispatchを含めると時間短縮にならなかった。

`--wavefront-transport-grouped` は `WaveActiveCountBits` と `WavePrefixCountBits` でwave内の生存レイを数え、各active waveが1回だけatomic reservationを行う。従来版は生存レイごとに1回予約する。512²全画素が対象なら、NVIDIAの32-lane waveを前提とする理論上の最大予約数は262144回から16384回へ16分の1になる（実際のactive wave数をGPU counterで採取した値ではない）。9条件で結果はatomic版と全成分一致したが、grouped / atomic のresident中央値比は9組中央値1.000で、時間短縮は確認できない。原子更新数を減らしただけでは、queue書込、secondary交差、barrier、shade dispatchが残るため全体時間に現れない可能性がある。

この単一bounce・小規模なshade処理では、RNG stateを含むtransport状態もwave集約も追加段の費用を回収しない。より長い経路、重い材質処理、indirect dispatch、複数material queueは未評価なので、一般的なwavefront path tracingの性能結論ではない。[全resident標本と比較コード](measurements/wavefront-transport.json) / [再現スクリプト](../tools/bench_wavefront_transport.py)

## 二つの compact queue で depth 3 の終端 emitter まで進む

`--wavefront-transport-2bounce` は一次hitから二次rayをqueue1へ詰め、次のstageで交差する。そこで diffuse/mirror に当たったrayは throughput と更新済みRNG stateを含めてqueue2へ詰め直し、4段目で三次rayを交差して終端emitterの寄与を加算する。各queueのrecordは44 B、二つのworst-case領域で512²時に22 MiBを確保する。queue2のcountはwavefront shaderがcounter[1]へ記録する。inline `--probe 10` も同じ2回までの散乱を追い、各rayを開始したoffset pointから次hit位置を再構成する。直接照明、MIS、glass/rough散乱、4回目以降のbounceは含まない。

RTX 4070 Ti / driver 621.47、Release、512²、1 sample、max depth 3、Cornell・many_lights・specular × 3 seed、各mode31 resident標本。GPU timestampはray generation、primary intersection/append、secondary intersection/requeue、tertiary intersection/emissionの4 dispatchを含み、AS構築、PSO、readback、ファイル保存を除く。全9組でRGBとterminal hit mask、distance AOVが一致した（最大絶対差0、mask差0）。

| scene | inline probe 10 ms | direct dispatch ms | indirect dispatch ms | direct / indirect | queue1 / 262144 | queue2 / 262144 |
|---|---:|---:|---:|---:|---:|---:|
| Cornell | 0.09626 | 0.15462 | 0.15155 | 1.020 | 257944 | 195113 |
| many lights | 0.07066 | 0.11162 | 0.11162 | 1.000 | 203644 | 97377 |
| specular | 0.09114 | 0.14746 | 0.14746 | 1.000 | 232293 | 162838 |

9組のinline / direct-wavefront比中央値は0.623。queue2 countからGPU上で `ceil(count/64)` groupを組み立てる `--wavefront-transport-2bounce-indirect` も加えた。これはcount→dispatch argsの1-group compute dispatch、UAV barrier、args bufferの状態遷移2回、ExecuteIndirectを追加し、queue consumerの余剰groupを省く。direct/indirect時間比の中央値は1.000で、indirectが短い組は4/9、directが短い組は2/9、残り3組は中央値同値だった。出力は全9組で直接dispatchと全成分一致（最大差0）。queue2が37.2%まで減るmany_lightsでも改善はなく、現状の小さなconsumerでは余剰laneを省く利益が引数生成と同期費用を回収しなかった。depth 3の全経路はこの測定で約1.61倍の時間で、間接dispatchも含めinlineを上回らない。より長い経路、複雑な材質、実atomic数の計測は未検証であり、path tracer全体へ外挿しない。[9組のresident標本と比較コード](measurements/wavefront-transport-2bounce.json) / [再現スクリプト](../tools/bench_wavefront_transport_2bounce.py)

## dispatch ごとの GPU timestamp 分解（256² / 512²）

上の 512² resident 中央値は render 範囲全体の timestamp だった。`rt_dxr` の wavefront モードでは各 stage dispatch の前後にも timestamp query を置き、`wavefront_stage_names` / `wavefront_stage_dispatch_ms`（median）/ `wavefront_stage_dispatch_samples_ms` を JSON に出す（通常 inline 経路と画素出力は不変）。

RTX 4070 Ti / driver 621.47、Release、1 spp、depth はモード既定（primary/compact=1, bounce/transport=2, 2bounce=3）、cornell/many_lights/specular を 256²/512² にした一時 scene、各 31 resident GPU timestamp 標本（AS/PSO/readback 除外）。[全 42 ケースの JSON](measurements/wavefront-stage-probe-256-512.json)

| res | scene | primary ms (gen+intersect) | compact ms (gen+intersect+shade) | transport ms (gen+intersect+shade) | 2bounce ms (+secondary) | queue/cap | q2/cap |
|---:|---|---:|---:|---:|---:|---:|---:|
| 256 | cornell | 0.0246 (0.009+0.012) | 0.0266 (0.007+0.012+0.003) | 0.0399 (0.007+0.014+0.014) | 0.0573 (...+0.011) | 98.4% | 74.3% |
| 256 | many_lights | 0.0246 (0.009+0.011) | 0.0256 (0.007+0.011+0.003) | 0.0348 (0.007+0.011+0.011) | 0.0440 (...+0.009) | 78.0% | 37.5% |
| 256 | specular | 0.0256 (0.009+0.012) | 0.0266 (0.007+0.013+0.003) | 0.0399 (0.007+0.014+0.014) | 0.0543 (...+0.011) | 88.7% | 62.1% |
| 512 | cornell | 0.0819 (0.042+0.037) | 0.0676 (0.019+0.038+0.006) | 0.1137 (0.020+0.048+0.042) | 0.1587 (...+0.038) | 98.4% | 74.6% |
| 512 | many_lights | 0.0809 (0.042+0.035) | 0.0645 (0.019+0.036+0.006) | 0.0911 (0.019+0.035+0.034) | 0.1147 (...+0.019) | 77.7% | 37.2% |
| 512 | specular | 0.0850 (0.042+0.039) | 0.0696 (0.020+0.039+0.006) | 0.1126 (0.019+0.048+0.041) | 0.1515 (...+0.032) | 88.6% | 62.3% |

この probe では intersect が最大寄与で、shade dispatch 自体は小さいが queue 書込・barrier・固定 launch の追加で全体は増える。many_lights で queue が 77.7% / q2 が 37.2% まで減っても grouped atomic / indirect dispatch は回収できなかった（direct/indirect は同等〜微悪）。512² primary の gen+intersect 合計が render 全体より小さいのは、render 全体に UAV barrier 等の stage 外コストも含むため。1 spp・depth 1–3 の wavefront 実験経路に限定した GPU 実測で、通常 32 spp/depth 6 の主経路や画質改善へは一般化しない。Nsight 2025.6.3 の `--trace=dx12-annotations` capture は `.nsys-rep/sqlite` を生成したが `dx12_gpu_marker_sum` / `dx12_pix_sum` が DX12 debug marker 不在で SKIPPED となり（RTX 4070 Ti / driver 621.47 / Win11、PIX runtime は build cache 済み）、PIX range の裏取りは未確定。
