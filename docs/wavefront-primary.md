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

この測定は wavefront path tracing 全体を否定しない。ガラス・rough散乱、radiance throughput、次bounce以降のqueue state、影レイ、材質別分類は未実装・未測定。次はthroughputと乱数状態をqueueへ持ち、二次散乱の寄与まで含む画素誤差と全dispatch費用を比較する。

再現:

~~~powershell
cmake --build build --target rt_dxr -j 8
.venv\Scripts\python.exe tools\bench_wavefront_primary.py
python tools\bench_wavefront_bounce.py
~~~

[全9組の resident 標本、PSO値、ray buffer容量](measurements/wavefront-primary.json)
[鏡面二次レイの全9組の resident 標本](measurements/wavefront-bounce.json)
