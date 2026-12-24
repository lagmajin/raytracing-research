# DXR wavefront 一次レイ分割プローブ

Issue #14 の最初の実装段階として、一次レイの生成と交差を別々の compute dispatch に分けた。これは完全な path tracer ではなく、一次ヒットの view-facing normal と粗さを出す AOV プローブである。現行 inline shader の `--probe 5` と同じ画素中央のレイ、同じ `intersect()`、同じ AOV 計算を使い、分割の費用を切り分ける。

## 実装

`--wavefront-primary` は次の2段を実行する。

1. 画素ごとにカメラレイを作り、`originMin` と `directionMax` の float4 2個（32 byte）で UAV に保存。
2. UAV barrier 後にそのレイを読み、DXR inline RayQuery で交差し、法線と粗さを出力。

全画素に1レイずつある固定容量配列で、終端レイの圧縮はしない。画素番号から出力先を直接決めるためID配列も不要。材料別キュー、間接レイ、影レイ、経路状態、キュー overflow はまだ扱わない。

`--wavefront-compact` は同じ生成・交差段にhit IDのcompactionを足す。生成段がhit countを0にし、UAV barrier後、交差段がhitごとに `InterlockedAdd` で位置を予約してpixel IDを32-bit queueへ書く。missは書かない。queue容量は最悪時の全画素数で固定し、consumer dispatchや間接dispatchはまだ実装していない。したがって有効ID数は減っても確保メモリは減らず、これはcompaction producerの初期実装である。

## RTX 4070 Ti の比較

Windows x64、RTX 4070 Ti、NVIDIA driver 621.47、Release、512²、1 ray/pixel、3 scene × 3 seed。各方式31回 resident dispatch の中央値を使い、seedごとに実行順をシャッフルした。GPU timestamp は描画 dispatch 範囲のみ。AS構築、PSO生成、readback、PFM保存は除外。inline は `--no-stats --probe 5`、staged は `--wavefront-primary`、compact は `--wavefront-compact`。全方式のPFMをseedごとに比較した。比較マトリクス全体を3回実行し、queue resetのUAV順序barrierを含む最終実装の3回目を下表とJSONに記録した。

| scene | inline ms | staged ms | inline / staged | staged の追加時間 |
|---|---:|---:|---:|---:|
| Cornell | 0.03379 | 0.07782 | 0.434 | 130% |
| many lights | 0.03072 | 0.07680 | 0.400 | 150% |
| specular | 0.03584 | 0.07987 | 0.449 | 123% |

9組のinline/staged速度比中央値は 0.434。つまり、この固定一次レイ workload では分割版のdispatch時間がinlineの約2.30倍だった。compact版の中央値は Cornell 0.06246 ms、many lights 0.06042 ms、specular 0.06349 msで、staged比の中央値は1.258倍速かった。hit数は順に262144/262144、220310/262144、262144/262144。PFMは全9 seedで両staged版とも全成分一致（最大絶対差0、RMS 0）。512²ではray buffer 8 MiB、compact queueは最大1 MiBを確保する。測定上compact版が速かった理由は未特定で、atomic appendの一般的な高速化とは解釈しない。queue consumerを含めないproducer-only比較であり、実際のpath tracingでの総利益は未測定。

この測定は wavefront path tracing 全体を否定しない。反射材質、長さの違う経路で同種仕事をまとめる処理、queue consumer、材質別分類は未実装・未測定。次はIssue #14に沿ってcompact queueを実際に読むshade段へ接続し、全画素dispatchとqueue count dispatchの費用を比較する。

再現:

~~~powershell
cmake --build build --target rt_dxr -j 8
.venv\Scripts\python.exe tools\bench_wavefront_primary.py
~~~

[全9組の resident 標本、PSO値、ray buffer容量](measurements/wavefront-primary.json)
