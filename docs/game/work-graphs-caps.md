# D3D12 Work Graphs の機能照会

Issue #62 の最初の確認として、`experiments/game/work_graphs_caps.cpp` がOS標準のD3D12ランタイムで物理GPUを列挙し、`D3D12_FEATURE_D3D12_OPTIONS21` の `WorkGraphsTier` を照会する。[Microsoft公式仕様](https://microsoft.github.io/DirectX-Specs/d3d/WorkGraphs.html#discovering-device-support-for-work-graphs) に従う。失敗した照会はHRESULTと `unknown` を表示し、非対応とは断定しない。device作成に失敗した場合も同様。Work Graphを作成・実行せず、レンダラーの既定経路には接続しない。新しいDLLのダウンロードは不要。

2026-12-26の手元実機: Windows `10.0.26300.0`、Windows SDKヘッダー `10.0.26100.0`、clang++ 22.1.3 `-O2`、RTX 4070 Ti、DXGIドライバー表示 `32.0.16.2147`、読み込まれたコア `C:\WINDOWS\SYSTEM32\D3D12Core.dll`。`D3D12CreateDevice` と `OPTIONS21` はともに `0x00000000`、Work Graphs Tier の数値は `10`（仕様上Tier 1.0）。`OPTIONS5` のDXR Tier数値は `12`。これは機能照会の結果であり、シェーダーのコンパイル、グラフ作成、レイ処理の実行や性能を確認したものではない。

```powershell
clang++ -std=c++17 -O2 experiments/game/work_graphs_caps.cpp -o work_graphs_caps.exe -ld3d12 -ldxgi
./work_graphs_caps.exe
```

SDKヘッダーに `D3D12_FEATURE_D3D12_OPTIONS21` が必要。別GPU、古いランタイム、Agility SDK版や複数ノードの実行は未検証。次段階では使用可能なDXC・実行環境の対応も別々に確認し、有界な単純グラフを既存dispatchやExecuteIndirectと、初期化とバックメモリを含めて比較する。GPU機能の存在は高速化を意味しない。
