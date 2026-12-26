# Issue #62: 2ノード・可変入力の分類プローブ

## 目的と範囲

[既存の単一ノード](work-graphs-minimal.md)から一歩進め、`experiments/game/work_graphs_classify.hlsl` は最初のbroadcastingノードで入力indexを分類し、条件に一致するindexだけをthreadノードへrecordとして渡す。選択されたindexは子ノードで16回の整数演算を行い、非選択と端数は番兵を書く。比較するcompute shaderは同じ分類と計算を一つのdispatchで行う方式と、分類結果をフラグ配列に保存し、barrier後に後段処理する2 dispatch方式の両方。2パス方式はcompactやindirect dispatchを使わず全indexを二度走査する。光線交差や実際のシェーディングではない。

CPU入力recordが`SV_DispatchGrid`を指定し、64スレッドのグループを1〜64個、実入力0〜4096件とマスクを実行時に変える。例えば `count=1024 mask=3` は256件、`mask=63` は16件が子ノードに入る。子ノード出力とcompute出力をCPUの独立した整数式および互いに比較し、端数まで検査する。`GetThreadNodeOutputRecords` と `OutputComplete` は選択・非選択の全スレッドが同じ制御フローで呼び、不要なスレッドは0 recordを要求する。64スレッド1グループにつき最大64 record。

## 実機と比較

Windows 10.0.26300.0、RTX 4070 Ti、DXGI driver 32.0.16.2147、Windows SDK 10.0.26100.0、DXC 1.9.0.5180、clang++ 22.1.3 `-O2`、システムD3D12Core。対象GPUの Work Graph tier を照会し、非対応または照会失敗なら終了コード77。上限256 MiBを超えるbacking memoryは拒否する。今回の照会値は **3,409,416 bytes** で、宣言した最大グリッド64と最大出力数を含む構成のドライバー依存値である。実使用量・VRAM全体ではない。前回の単一ノード6,152 bytesとはノード、上限、生成ワークが異なり、機能単体の固定費差として比較できない。

各ケースは初期化dispatchの後8回warmup、3方式の実行順を巡回させた32組のGPU timestamp中央値。各区間はdispatch前後のGPUタイムスタンプ間であり、CPUによる記録・投入・待機、PSO/グラフ作成、backing初期化、方式間のUAV barrier、読戻しは含まない。**2パス内の分類結果のUAV barrierとPSO切替は2パスの測定区間に含む。** timestamp周波数は1 GHzだが、短いdispatchは約1.024 µs刻みで量子化し、最大603 µs以上の外れ値が出た。各行は別プロセスでの1回ずつの値であり、統計的な一般性能は示さない。

| count | mask | グループ | 子record | Work Graph µs | 融合compute µs | 2パスcompute µs | 一致した出力 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0 | 1 | 0 | 15.360 | 1.024 | 2.048 | 64 / 64 |
| 1 | 0 | 1 | 1 | 18.432 | 1.024 | 2.048 | 64 / 64 |
| 64 | 0 | 1 | 64 | 18.432 | 2.048 | 2.048 | 64 / 64 |
| 65 | 0 | 2 | 65 | 18.432 | 2.048 | 2.048 | 128 / 128 |
| 1024 | 3 | 16 | 256 | 19.456 | 1.360 | 3.072 | 1024 / 1024 |
| 1024 | 63 | 16 | 16 | 19.456 | 1.024 | 2.048 | 1024 / 1024 |
| 4096 | 0 | 64 | 4096 | 19.456 | 2.048 | 3.072 | 4096 / 4096 |
| 4096 | 63 | 64 | 64 | 19.456 | 2.048 | 2.560 | 4096 / 4096 |

この人工的な簡単な分類では2ノード方式の利点は見えず、融合computeとフラグ経由の2パスcomputeの方が低い測定値だった。2パスのフラグはindexあたり4 bytes、4096件では16,384 bytesのGPUバッファを別途使い、全要素を2回走査する。Work Graphは上記backingを要求するが、キャッシュや実転送量は未測定。実際のwavefrontのcompact・indirect・キュー転送を含む基準ではないので、Work Graphがそれらより遅いとは言えない。固定16回の整数演算で真のBRDF、可視性や二次レイを代用できず、生成ワークの依存、異なる材質、ノード間の共有データ、occupancy、画像やDXRは未検証。レンダラーへの採用は保留。

## 再現

```powershell
dxc -T lib_6_8 -D WORK_GRAPH=1 -Fo build/work_graphs_classify.dxil experiments/game/work_graphs_classify.hlsl
dxc -T cs_6_8 -E main -Fo build/work_graphs_classify_compute.dxil experiments/game/work_graphs_classify.hlsl
dxc -T cs_6_8 -D TWO_PASS=1 -E classifyCS -Fo build/work_graphs_classify_first.dxil experiments/game/work_graphs_classify.hlsl
dxc -T cs_6_8 -D TWO_PASS=1 -E shadeCS -Fo build/work_graphs_classify_second.dxil experiments/game/work_graphs_classify.hlsl
clang++ -std=c++17 -O2 experiments/game/work_graphs_classify.cpp -o build/work_graphs_classify.exe -ld3d12 -ldxgi
build/work_graphs_classify.exe build/work_graphs_classify.dxil build/work_graphs_classify_compute.dxil build/work_graphs_classify_first.dxil build/work_graphs_classify_second.dxil 1024 3
```

HLSLのノード出力・recordの仕様については [Microsoft Work Graphs 仕様](https://microsoft.github.io/DirectX-Specs/d3d/WorkGraphs.html) を参照。
