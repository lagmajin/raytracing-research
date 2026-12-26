# 美的レイトレ研究

美的な候補の作成と人間による比較のための独立部門。実験は `experiments/aesthetic/`、生成物は `results/aesthetic/` に置く。既定レンダラーや物理精度・性能の評価を変更しない。

| 項目 | 実験 |
|---|---|
| 比較票の基盤 | [スタジオのパイロット](studio-pilot.md) |
| シーン間での露出比較 | [露出の転移](exposure-transfer.md) |
| 測光と表示曲線 | [トーンマップと測光](tonemap-metering.md) |
| 照明 | [固定光束の照明比較](fixed-flux-lighting.md) |
| 構図 | [マスクを使う構図探索](composition-mask-search.md) |
| 被写体分離 | [背景と被写体の比較](subject-separation.md) |
| 時間変化 | [露出の時間調整](temporal-exposure.md) |
| 色彩 | [OKLabの色彩比較](color-grading.md) |
| 材質 | [金属の照明角と表示コントラスト](metal-angle-contrast.md)・[未見シーンでの追試](metal-angle-holdout.md) |
| 撮影スタイル設定 | [high-key、low-key、backlight の保存と再読込](cinematography-presets.md) |

現時点では人間の好みは収集していない。明暗、色差、輪郭などの指標は代理値であり、美的な優劣や意図が人に伝わったかを保証しない。各実験の再現条件、失敗例、画像生成と表示処理の区別は個別記録に記載する。
