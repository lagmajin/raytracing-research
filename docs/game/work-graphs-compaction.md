# Issue #62: コンパクションと間接dispatchを含む対照

## 比較対象

[2ノードの分類プローブ](work-graphs-classification.md)を発展させ、`experiments/game/work_graphs_compaction.{hlsl,cpp}` は同一の入力0〜4096件、選択条件、16回の整数演算、番兵付き出力について次の3方式を比較する。

1. **Work Graph**: broadcastingノードが選択されたindexをthreadノードにrecordとして送る。
2. **融合compute**: 同じ分類と計算を単一dispatchで実施。
3. **compact + ExecuteIndirect**: カウンタ初期化→分類とatomic append→dispatch引数生成→`ExecuteIndirect`で選択要素のみ後段処理。分類で全出力を番兵初期化する。

3方式の出力を独立したCPUの整数式と比較する。間接dispatchは要素0件でも安全に1グループ発行し、全スレッドが範囲外として終了する。全入力が選択されてもキューは丸めた全入力数だけ確保しており、最大4096件。カウンタとキューのUAV barrier、引数バッファの UAV↔INDIRECT 状態遷移、PSO切替はcompact方式の測定区間に含む。方式間の競合を防ぐbarrier、CPUのコマンド生成・投入・待機、全PSO/グラフ生成、backing初期化と結果読戻しは含まない。

このcompact方式は単純な全体atomicであり、接頭和、wave単位集約、複数キュー、永続スレッドなどの最適化を試していない。比較は単一分類・単一後段の人工処理であって、DXR交差、非同期レイキュー、実BRDF、画像誤差を評価していない。

比較の後段負荷は `WORK_ITERS` でコンパイル時に変更できる。CPUが期待値を検証できるよう、実行時最後の引数にも同じ回数を指定する。省略時の両方の既定値は16。数値が一致しないシェーダーと引数を混在させれば選択入力では正しさ検査が失敗する。

## 実機結果

Windows 10.0.26300.0、RTX 4070 Ti、driver 32.0.16.2147、DXC 1.9.0.5180、Windows SDK 10.0.26100.0、clang++ 22.1.3 `-O2`、システムD3D12Core。GPUタイムスタンプで各方式8回warmup後、順序を循環した32回の中央値。タイムスタンプの周波数は1 GHzだが値は約1.024 µs刻み、最大22 msを超える外れ値も観測し、各行は別プロセス1回のため、微小負荷の性能差の精密な推定ではない。

| count | mask | 選択件数 | Work Graph µs | 融合compute µs | compact + indirect µs | 全出力一致 |
|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0 | 0 | 14.336 | 1.024 | 4.096 | 64 / 64 |
| 1 | 0 | 1 | 17.408 | 1.024 | 4.096 | 64 / 64 |
| 65 | 0 | 65 | 17.920 | 1.024 | 4.096 | 128 / 128 |
| 1024 | 0 | 1024 | 18.432 | 1.024 | 5.120 | 1024 / 1024 |
| 1024 | 3 | 256 | 18.432 | 1.024 | 4.096 | 1024 / 1024 |
| 1024 | 63 | 16 | 17.408 | 1.024 | 4.096 | 1024 / 1024 |
| 4096 | 0 | 4096 | 18.432 | 1.024 | 5.120 | 4096 / 4096 |
| 4096 | 3 | 1024 | 18.432 | 1.024 | 4.096 | 4096 / 4096 |
| 4096 | 63 | 64 | 18.432 | 1.024 | 4.096 | 4096 / 4096 |

Work Graphは3,409,416 Bのbacking memoryを要求した。compact側は入力数を64の倍数に切り上げた `4×件数` Bのキューと、カウンタ4 B、dispatch引数12 Bを追加する。4096件では16,400 B（出力バッファ・配置アラインメントを除く）。これは確保要求の比較であり、実消費VRAMや帯域ではない。今回の単純な負荷では融合computeが最も短く、compactとWork Graphは各段階の管理費用が出る。低い選択率や複雑な後段、複数材質で逆転する可能性を排除するものではない。既定レンダラーへは導入しない。

### 整数演算を増やした試験

`WORK_ITERS=1024` を全関係シェーダーで指定し、4096入力に対して3プロセスずつ試した。mask 0（4096件）・mask 3（1024件）の各プロセスの中央値は、いずれも Work Graph 25.600 µs、融合compute 8.192 µs、compact + indirect 12.288 µs。mask 63（64件）は25.600 / 8.192 / 11.264 µs。各プロセスで32回ずつ測り全出力がCPU式と一致した。maskごとの差はこの短い測定の分解能と負荷分布に強く依存し、選択率だけから所要時間が比例すると仮定できない。単純な依存連鎖の整数演算であり、高負荷シェーディングやレイトレ時間の代替ではない。

## 再現

```powershell
dxc -T lib_6_8 -D WORK_GRAPH=1 -Fo build/work_graphs_compaction.dxil experiments/game/work_graphs_compaction.hlsl
dxc -T cs_6_8 -E main -Fo build/work_graphs_compaction_fused.dxil experiments/game/work_graphs_compaction.hlsl
foreach ($entry in @('resetCS','classifyCS','argumentsCS','shadeCS')) {
  dxc -T cs_6_8 -D COMPACT=1 -E $entry -Fo "build/work_graphs_compaction_$entry.dxil" experiments/game/work_graphs_compaction.hlsl
}
clang++ -std=c++17 -O2 experiments/game/work_graphs_compaction.cpp -o build/work_graphs_compaction.exe -ld3d12 -ldxgi
build/work_graphs_compaction.exe build/work_graphs_compaction.dxil build/work_graphs_compaction_fused.dxil build/work_graphs_compaction_resetCS.dxil build/work_graphs_compaction_classifyCS.dxil build/work_graphs_compaction_argumentsCS.dxil build/work_graphs_compaction_shadeCS.dxil 1024 3
```

1024回の試験では上の各DXC呼び出しに `-D WORK_ITERS=1024` を加え、全生成物を別名にして、実行引数を `4096 3 1024` とする。
