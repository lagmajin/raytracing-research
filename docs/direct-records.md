# GPU用面データのキャッシュと並列起動

[前回](startup-alloc.md)の選定構成をbaseとした。RTX 4070 Ti 621.47、Windows Release、Kitchen 1080p、動的512角（DXR球、VK四角形）、2標本、深度4、seed 42。16フレーム中先頭2枚を除いたGPU中央値、各方式を正逆順で2回測り平均。seed行のみ初回作成1回。起動はDXRがmainから常駐ループ直前、VKがプロセス開始からview_ready。全体は保存・終了込み。CPUはピーク作業セット、VRAMは記録時点のlocal最大値で瞬間ピーク保証なし。各API・シーン内の最終PFMは全て同一。[生データ](measurements/direct-records.json)。

|条件|起動ms|全体ms|GPU ms|CPU MiB|VRAM MiB|
|---|---:|---:|---:|---:|---:|
| dxr dynamic seed | 485.21 | 787.15 | 1.21 | 167.46 | 90.09 |
| dxr dynamic base | 516.22 | 757.56 | 1.21 | 168.45 | 90.09 |
| dxr dynamic parallel | 491.24 | 750.39 | 1.26 | 168.31 | 90.09 |
| dxr dynamic packed | 528.31 | 771.93 | 1.21 | 167.84 | 90.09 |
| dxr dynamic direct | 763.36 | 1043.26 | 1.23 | 302.16 | 90.22 |
| dxr kitchen seed | 1911.33 | 2430.46 | 17.15 | 1789.98 | 658.44 |
| dxr kitchen base | 1657.7 | 2095.53 | 16.33 | 1793.05 | 658.44 |
| dxr kitchen parallel | 1365.17 | 1803.16 | 16.3 | 1791.68 | 658.44 |
| dxr kitchen packed | 1465.26 | 1911.49 | 16.19 | 1942.06 | 658.44 |
| dxr kitchen direct | 1716.2 | 2140.83 | 14.37 | 1917.74 | 807.26 |
| vk dynamic seed | 235.37 | 347.43 | 0.33 | 200.5 | 117.67 |
| vk dynamic base | 202.21 | 316.59 | 0.33 | 198.46 | 117.67 |
| vk dynamic packed | 197.61 | 311.54 | 0.33 | 202.84 | 117.67 |
| vk kitchen seed | 2516.37 | 2893.64 | 11.87 | 2810.66 | 1136.73 |
| vk kitchen base | 2049.27 | 2456.82 | 12.31 | 2810.76 | 1136.73 |
| vk kitchen packed | 2192.05 | 2572.38 | 11.87 | 2943.2 | 1136.73 |

DXR KitchenでRT_OVERLAP_INIT=1をselectedに採用。プレビュー機能を有効化した後にデバイス生成と読み込みを重ねる。動的は差が不安定。VK interactiveは元々並列。packedは並列化にRT_PACKED_CACHEを追加し、面属性の初期生成を省く。頂点生成・並べ替え・加速構造構築は残る。入力末尾のパディングをキーから除外した。信頼できるローカルディレクトリ専用。VK動的の約5ms差は2回だけなので保留。

directはさらにRT_DIRECT_VRAM=1。DXRのDirectStorage 1.3でファイルからDEFAULTバッファへの要求が4回成功。ディスクの物理DMA経路は未確認。検証用CPUマップ・面データ複製と後処理後の照合、キュー作成・完了待ちが残る。Kitchenでは常駐GPU時間が短い一方、並列版比で起動とVRAMが悪化し保留。VKは従来のステージング。D3D12共有リソースのインポートは未実装。

前回のフィクスチャとバイナリ配置でRT_DSTORAGE_ROOTに展開済みSDKを指定して両ターゲットを再ビルドし、python experiments/renderer-performance/direct_records.py 空の作業ディレクトリ を実行。OSのファイルキャッシュは消去していない。

## 次に検証する候補（未測定）

[shocker_0x15の発表](https://speakerdeck.com/shocker_0x15/scan-with-decoupled-look-back-and-onesweep-radix-sort)と[GfxExp](https://github.com/shocker-0x15/GfxExp/tree/b3303826086fe2ef3a606aabc5ebbec74443accd)から以下を選んだ。

1. regir/gpu_kernels/build_cell_reservoirs.cu の最終参照から8フレームを超えたセルの更新省略。動的光源で履歴を無効化し、新規セルは通常抽選へ戻す。更新数と画質を比較。
2. [既存の方向3ビット交換](ray-order.md)を基準に、全画面キューのインデックスだけを8分類する安定な散布を比較。Onesweepの全桁処理は材質等を含む長いキー向け。前方進行が保証できない場合は複数dispatchのscanを使う。
3. svgf/gpu_kernels/svgf.cu の汎用版と3×3専用版を参照。既存のタイル版と分散推定・履歴書き戻し込みの帯域とGPU時間を比べる。
