# 2026-12-27　所有研究リポジトリ横断レビュー

## 今回の問い

自分の研究リポジトリから、コアのレイトレ計算削減に再利用できる方法を探した。参照先の測定値をこのレンダラーの性能として扱わず、数式・実験設計・実装候補を分けて確認した。Issue は更新順に取得し、#52、#20、#16、#35 の最新コメントまで確認した。

## 参照差分と判断

- [provable-skips](https://github.com/lagmajin/provable-skips/compare/8f8316d5de82319e50902726ba6060ac09e9f3f4...e2c68b5d86301708c5875ad94b23131bd443f482): 更新は Lyapunov/DAG のキャッシュ・プロファイル切替、再標本化、統計推定など。新しいBVH交差スキップの差分ではない。グラフ向けキャッシュの考え方は、依存キーと再利用期間を明示する一般原則として記録するが、BVHへの直接移植は根拠不足。
- [wavelet-render-research B3D-5](https://github.com/lagmajin/wavelet-render-research/blob/074e0dabfdb1bd27c3c72b89d0ce4dc5f9b24b67/experiments/expB3d_adaptive_sampling.mjs): 64点の3D probeから隣接差中央値/全レンジで場を分類し、予算別設定を選ぶ。これは既知の合成3D場でのRMSE結果で、パストレーサー画像や画素SPP配分の結果ではない。2D RGB画像へそのまま写すと、4×4 probe が周期checkerboardを piecewise-smooth と誤分類する反例が出た。phase-offset を2つ使っても、この入力では解消しなかった。よって自動SPP配分への採用を見送り、分類器は作業ツリーに残さない。
- [computational-finance-cg](https://github.com/lagmajin/computational-finance-cg/compare/db7be0128268a00ec55e5191ba8ba63f7d44f0e9...1ed83ee2b3bc93e3f662cda1b4e547aa8da04838): 主な新規内容は最適停止やゲーム等の exact core とRR/SMCの橋渡し実験。既存の[depth MLMC比較](depth-mlmc.md)はCornellで描画段階のMSE改善、GGXで悪化、両場面でプロセス込み壁時間が悪化しており、標準採用しない判断を維持する。一方、RRの反対称ペア案は本 renderer のCPUに実験フラグとして実装した。2場面・計144 seedでは補正MSE比が約0.998〜0.999、描画時間比は約1.005〜1.012で、画質差は小さく高速化は確認できない。詳細は[RR反対称ペア実験](guided-roulette.md#隣接パスのrr反対称ペア実験)。
- [nuclear-transport-research](https://github.com/lagmajin/nuclear-transport-research): 参照 main の SHA は `2fefac9fd087bde1e5fd15b3775a32014205b2ce`。manifest 記載からの比較 API は404となったため、コミット差分を未確認として扱う。既知の重み窓や輸送実験を今回のBVHへ性能根拠なしに適用しない。
- [led-research](https://github.com/lagmajin/led-research/compare/fe369deed93b7ae32d4fa9eaed2a03cf853744e0...e4f43dd4a7e57a189c1d67333c66d43438bb35ec): 多数の新規シーンで測光・分光・近接照明・反射を検証し、最新差分では混合光の波長抽選と照明状態による光束変化を扱う。色輸送の研究でありコア交差回数の削減ではないため今回の依頼では採用しない。Issue #35 の shadow-bundle への反例（同じ遮蔽物の可視性を独立積とみなせない）も新方式として再利用しない。

## 実験・実装の結果

wavelet B3D-5 の feature を 2D画像用に試作し、Cornell CPU pilot で記録を確認した。実装中の仮説検査で周期パターンのエイリアシングが判明したため、候補コードは取り除いた。採用した計算削減はない。これは失敗ではなく、3Dスカラー場の結果を画像サンプル予算へ直接転用できない適用境界の確認である。

### Issue #20 と GGX RIS の重複評価

Issue #20 の更新コメントにあった `led-research` 実験81（第一面と後続面のBSDF処理を分け、無効側の評価を避ける）を、DXR の GGX RIS へ照合した。RIS 候補の重み計算で `ggxWeight` を行い、選ばれた候補の直接照明でも同じ重みを再計算するため、選択時に tint を保持する変更を試した。

Release DXC `-O3`、RTX 4070 Ti、`scenes/rough.rt`、32 spp、深度6、RIS 8候補で前後を同じ seed で比較し、PFM は完全一致した。8組の交互実行では GPU dispatch 中央値が 1.55802 ms → 1.55597 ms、対応比の中央値は 1.000。さらに DXIL dump の `dx.op` 呼出し総数は前後とも 1701、種類別の個数も一致した。従ってソース上の再利用は追加命令削減になっておらず、測定でも高速化を確認できなかった。変更は撤去した。

ここから、数式上・ソース上の重複を減らしても、最適化済みシェーダーですでに共通化されていれば実行命令は減らないことを確認した。今後はソースの呼出し回数だけを成果指標にせず、DXILの命令・レジスター/実測時間も確認する。今回の時間比は変動が大きく小差を結論できない。

### Issue の継続確認

更新順Issueを再確認した。#16 のLight Treeは既存CPU/DXR実装と測定済み方式の継続課題、#35 は遮蔽可視性の相関を保つ束判定課題で、個別可視率の積を使わない。#54 の静的/動的遮蔽キャッシュと#59 のpilotタイル配分はCPUで検証済みだが、現状の測定範囲を越えたGPU・固定時間の改善は未確認。既存試験を新規採用として重複させない。

次に再利用価値が高い候補は、参照側の新差分待ち、または [raytracing-research Issue #16](https://github.com/lagmajin/raytracing-research/issues/16) の Light Tree 継続検証、[Issue #35](https://github.com/lagmajin/raytracing-research/issues/35) の遮蔽相関付きshadow候補削減である。後者は積の不正確さを回避する推定量と誤差評価が必要で、単純な積近似を入れない。

## 制約

分類器は合成2D入力の反例を得た段階で撤去したため、画質比較には進めていない。RIS の同一 seed 画像は一致したが、8組の小さな GPU 時間差は速度改善の根拠にならなかった。nuclear repo compare endpoint の失敗は未確認として残す。
