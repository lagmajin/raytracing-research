# Work Graph と通常computeの最小実行比較

Issue #62の実行可能性確認。`experiments/game/work_graphs_minimal.hlsl` の単一ノードとcompute shaderはともに64スレッドで `output[i] = 17*i+3` を書く。`experiments/game/work_graphs_run.cpp` がWork Graphの機能を照会し、非対応・照会失敗時は実行せず終了コード77を返す。対応時はbacking memoryを最大256 MiBに制限し、各方式で別々のバッファに書き、GPU終了後に64要素すべてをCPUで式および相互に比較する。

2026-12-26、Windows `10.0.26300.0`、システムD3D12Core、RTX 4070 Ti、DXGIドライバー `32.0.16.2147`、Windows SDK `10.0.26100.0`、clang++ 22.1.3 `-O2`、既存DXC `1.9.0.5180` で実行。Work Graphの `MaxSizeInBytes` は6,152バイト、通常computeと **64/64値一致**。この値はこのグラフ・ドライバーの要求であり一般化できない。

```powershell
dxc -T lib_6_8 -D WORK_GRAPH=1 -Fo build/work_graphs_minimal.dxil experiments/game/work_graphs_minimal.hlsl
dxc -T cs_6_8 -E main -Fo build/work_graphs_compare.dxil experiments/game/work_graphs_minimal.hlsl
clang++ -std=c++17 -O2 experiments/game/work_graphs_run.cpp -o build/work_graphs_run.exe -ld3d12 -ldxgi
build/work_graphs_run.exe build/work_graphs_minimal.dxil build/work_graphs_compare.dxil
```

各dispatch直前・直後のGPU timestampを使い、1回の初期dispatchと8組のウォームアップを除いて32組を採取する。Work Graphとcomputeの投入順序は組ごとに交替し、UAVとbackingメモリ再利用のためのバリアは測定区間外に置く。backing初期化、CPU提出、待機、作成・読戻しは測定区間に含まない。キューのtimestamp周波数は1 GHzだったが、結果は約1.024 µs刻みで量子化しており、短い単発dispatchの値は測定分解能・クエリの影響を強く受ける。

3プロセス実行の各32回の中央値は、Work Graphが **8.192、8.192、9.216 µs**、computeが **1.024、1.024、1.536 µs**。Work Graphの最大値はそれぞれ240.640、265.216、274.432 µsと外れ値が大きかった。いずれも64/64値一致。これは単一の小さな64スレッド演算に限る実測で、初期化やCPU費用を含む総時間でも、レイトレ処理の速度比較でもない。

単一ノード・固定1グループ・固定1入力レコードだけを確認した。レイ交差、ノード間キュー、材料分類、複数バウンス、同期・構築込み比較、GPUメモリや占有率は未検証。グラフはDXR内部BVHを変更しない。通常レンダラーには組み込んでいない。
