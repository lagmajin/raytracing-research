# 参照元の更新確認

[固定した版](sources.json)の変更差分を 2026-12-23 に確認した。
各結果は参照元の変更と、このリポジトリで行った検証を区別する。

| 参照元 | 新しい内容 | 判断 |
|---|---|---|
| provable-skips | 113–114 求積、371–372 丸め誤差の分布 | 371 の標準偏差と歪度の取り違えを再現した。[Issue #10](https://github.com/lagmajin/provable-skips/issues/10) と [PR #11](https://github.com/lagmajin/provable-skips/pull/11) に報告した。 |
| rendering-research-sub1 | 既存の 11 Hutchinson を再検証 | [輸送トレース](transport-trace.md)で既知項を除く効果を試した。説明式の不一致を [Issue #6](https://github.com/lagmajin/rendering-research-sub1/issues/6)、再現コードを [PR #7](https://github.com/lagmajin/rendering-research-sub1/pull/7) に報告した。 |
| wavelet-render-research | D4 多段 GPU、時間方向の可視性、適応サンプリング | GPU 検証の [PR #4](https://github.com/lagmajin/wavelet-render-research/pull/4)、可変キャッシュの [PR #6](https://github.com/lagmajin/wavelet-render-research/pull/6)、余裕の更新の [PR #8](https://github.com/lagmajin/wavelet-render-research/pull/8)、兄弟葉の統合復元の [PR #10](https://github.com/lagmajin/wavelet-render-research/pull/10) を提出した。D4 多段の最大絶対誤差は 2.44e-4、相対 L2 は 2.41e-7。 |
| OzakiFluids | 共有指数と補償演算の公平な比較 | [共有指数の境界試験](shared-bounds.md)で最近接丸めの取りこぼしと外向き丸めの候補増を検証した。流体の GPU 速度は移植していない。 |
| nuclear-transport-research | 033–041 支持、零初期化、訪問頻度、二次モーメント | [誘導場の保存精度](positive-guide.md)を検証した。正の支持だけでは長い経路の重み分散を保証しない。[Issue #1](https://github.com/lagmajin/nuclear-transport-research/issues/1) と [PR #3](https://github.com/lagmajin/nuclear-transport-research/pull/3) の対照例が関連する。 |

GPU の相対誤差は参照ベクトル全体の L2 ノルムに対する比で、画素ごとの最大相対誤差とは異なる。
研究元の PR は自動マージしない。

時間方向の可視性では、N=64、24 フレームの試験で古い余裕を再利用した際に 1375 葉が誤分類された。
移動距離を毎回差し引くと 0 葉になった。N=128 の最終フレームでは幾何評価が全体 749 回に対し 987 回となり、
周期的再構築の費用比較も変わった。[Issue #7](https://github.com/lagmajin/wavelet-render-research/issues/7)に記録した。
葉の誤分類数は画像誤差ではなく、実時間も未測定である。

適応サンプリングの shrink 追加時に兄弟葉の統合処理が消え、merge 設定が無効になった。
scene、予算 1024、seed 1 で旧版の統合あり 106 葉に対し現版は 112 葉だった。
[Issue #9](https://github.com/lagmajin/wavelet-render-research/issues/9) と
[PR #10](https://github.com/lagmajin/wavelet-render-research/pull/10) に再現と修正を提出した。
