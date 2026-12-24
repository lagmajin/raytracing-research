# DXR wavefront 一次レイ分割プローブ

Issue #14 の最初の実装段階として、一次レイの生成と交差を別々の compute dispatch に分けた。これは完全な path tracer ではなく、一次ヒットの view-facing normal と粗さを出す AOV プローブである。現行 inline shader の `--probe 5` と同じ画素中央のレイ、同じ `intersect()`、同じ AOV 計算を使い、分割の費用を切り分ける。

## 実装

`--wavefront-primary` は次の2段を実行する。

1. 画素ごとにカメラレイを作り、`originMin` と `directionMax` の float4 2個（32 byte）で UAV に保存。
2. UAV barrier 後にそのレイを読み、DXR inline RayQuery で交差し、法線と粗さを出力。

全画素に1レイずつある固定容量配列で、終端レイの圧縮はしない。画素番号から出力先を直接決めるためID配列も不要。材料別キュー、間接レイ、影レイ、経路状態、キュー overflow はまだ扱わない。

## RTX 4070 Ti の比較

Windows x64、NVIDIA driver 621.47、Release、512²、1 ray/pixel、3 scene × 3 seed。各方式31回 resident dispatch の中央値を使い、seedごとに実行順をシャッフルした。GPU timestamp は描画 dispatch 範囲のみ。AS構築、PSO生成、readback、PFM保存は除外。inline は `--no-stats --probe 5`、staged は `--wavefront-primary`。PFM全成分を各 seed で比較した。

| scene | inline ms | staged ms | inline / staged | staged の追加時間 |
|---|---:|---:|---:|---:|
| Cornell | 0.03379 | 0.07782 | 0.434 | 130% |
| many lights | 0.03072 | 0.07578 | 0.405 | 147% |
| specular | 0.03584 | 0.07885 | 0.455 | 120% |

9組の速度比中央値は inline/staged = 0.440。つまり、この固定一次レイ workload では分割版の dispatch 時間が inline の約2.27倍だった。PFM は9/9 seedで全成分一致（最大絶対差0、RMS 0）。512² の ray buffer は 8,388,608 byte（8 MiB）。32 byte/レイの読み書き、追加dispatch、UAV barrierを支払い、分割で隠せる異種仕事やレーン損失はこの一次AOVにないため、速度改善にはならなかった。

この測定は wavefront path tracing 全体を否定しない。反射材質、長さの違う経路、終了レイの圧縮で同種仕事をまとめられる workload は未実装・未測定。次は Issue #14 に沿って hit / material 分類と生存レイ圧縮を別々に足し、追加のdispatch・キュー容量・読み書き・出力差を含めて比較する。

再現:

~~~powershell
cmake --build build --target rt_dxr -j 8
.venv\Scripts\python.exe tools\bench_wavefront_primary.py
~~~

[全9組の resident 標本、PSO値、ray buffer容量](measurements/wavefront-primary.json)
