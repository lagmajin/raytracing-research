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

## 鏡面二次レイをcompact queueで処理する

`--wavefront-bounce` は中心カメラレイを生成し、一次交差でミラー材質のhitだけを分類してsecondary reflection rayをqueueへ入れ、3段目で二次交差を実行して `--probe 6` と同じAOVの反射hit距離を戻す。queue recordはpixel IDとray origin/directionの7個の32-bit word（28 byte）。これはミラー一次hitに限った深度2の診断で、拡散・ガラス・rough材質の散乱、次のbounce、radiance throughputは扱わない。

| scene | inline probe 6 ms | wavefront bounce ms | inline / wavefront | mirror queue / 262144 |
|---|---:|---:|---:|---:|
| Cornell | 0.03379 | 0.06349 | 0.532 | 0 |
| many lights | 0.03072 | 0.06144 | 0.500 | 0 |
| specular | 0.03891 | 0.07270 | 0.535 | 23858 |

RTX 4070 Ti、driver 621.47、512²、1 sample、深度2、3 scene × 3 seed、各31 resident timestamp標本。GPU時間はray generation、primary intersection/classification、secondary queueの交差とscatterを含む。9組の速度比中央値は0.528（wavefront側が約1.89倍の時間）。specular sceneでは一次hitの9.1%がミラーで、secondary queueはworst-case 7 MiBを確保した。PFM/AOV値は `--probe 6` と全組で1e-5以内、最大絶対差6.47e-6、RMS最大1.14e-7。反射方向と交点の計算順序が異なるためbit一致ではなく有限精度差が残る。queue化で一次ミラーhitの後続交差を分けたが、この小さな経路数ではdispatchとqueue trafficが費用を上回った。[全resident標本](measurements/wavefront-bounce.json)

この測定は wavefront path tracing 全体を否定しない。拡散・ガラス・rough散乱、次bounce以降のqueue state、影レイ、材質別分類は未実装・未測定。次は少なくとも拡散bounceの方向とthroughputをqueue stateへ持ち、同じ標本列の画素誤差と全dispatch費用を比較する。

再現:

~~~powershell
cmake --build build --target rt_dxr -j 8
.venv\Scripts\python.exe tools\bench_wavefront_primary.py
python tools\bench_wavefront_bounce.py
~~~

[全9組の resident 標本、PSO値、ray buffer容量](measurements/wavefront-primary.json)
[鏡面二次レイの全9組の resident 標本](measurements/wavefront-bounce.json)
