# 2026-12-27 参照元差分確認

作業開始時に `gh issue list --state all --search "sort:updated-desc" --limit 30` を実行。先頭は #58 で、本文と全コメントを確認した。直近は色・法線の共有選択に関する限定ベンチマーク報告。今回の検証案と既存報告は重複せず、異解像度マップの結合確率という未確認点を補う。

`tools/check_sources.ps1` の結果、13件中11件は manifest と一致し、provable-skips と led-research の2件が更新。検証後の再確認で provable-skips に追加コミットが見つかったため、差分確認を続けて最新 SHA まで追跡した。

- [provable-skips](https://github.com/lagmajin/provable-skips/compare/e2c68b5d86301708c5875ad94b23131bd443f482...f8c5697e219c403bffb8d6ab0b759f3a95dfb6e4): 複合中点則の共有節点数と追加評価数の最適化、影履歴の残差推定と信頼度切替、Wave包囲判定、ランダム辺プローブを追加。続く更新は多段中点格子の全体最適化とWave幅別影判定。中点則では評価を減らしても計時が悪化する例があり、RTX 4070 Ti の影判定は4〜32レーン全て基準より遅い。ランダム辺プローブは解析確率と有限標本を分ける考え方が参考になるが、推定対象が違うので方法・性能値を移植しない。
- [led-research](https://github.com/lagmajin/led-research/compare/0338920b7463d3462fbe5507b551b552dc36be51...e83b7acc2802d5659ed56ea57ed77e3108ea81a3): 光源・散乱回数別の分光寄与、ハロゲン配光と反射鏡、OLED独立照度試験を追加。加法結果は線形な有限打切り画像の恒等式で、独立標本差分にはノイズが残る。仮想器具の光線追跡は今回の共有テクセル確率とは対象が異なり、移植できる検証結果はない。

検討済み SHA は [docs/sources.json](../../docs/sources.json) に記録した。参照リポジトリへの変更・投稿はしていない。今回の異解像度確率列挙と CPU 有限参照は[実験記録](shared_texture_joint_probability.md)を参照。

参照提案の小試験としてランダム辺プローブを64×64合成テクスチャに適用した。seed 18058、100000試行で、固定4×4は1/2/8 texel checkerを全て見落とした。8ランダム辺の1本以上判定は checker 1/2/8 で理論検出率 1.000/0.996/0.610、単一白 texel は0.00396。周期 alias の軽減にはなるが単一 texelと低面積特徴を見逃すため、自動配分への採用は保留。条件は[試作ノート](texture_edge_probe.md)。
