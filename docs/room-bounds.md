# 室内の探索上限と不透明BLAS

[前回の移動列](room-fast.md)で openingsfast を使用。Windows、RTX 4070 Ti、621.47、Vulkan Release。rt_nri_vk_gbuffer_probe と rt_projected_vk を build-hybrid-preview-vulkan にビルドし、python experiments/renderer-performance/room_fast.py --bounds を実行。

- --room-bound は全頂点の原点からの最大距離を倍精度で求め、切り上げて1を加えた R を特殊化定数107に渡す。球は凸なので三角形も内部。正規化方向で一次は 1.001×カメラの原点距離＋R、二次は 2R で打ち切れる。視点が動いても R は不変。影線分は既存の光源まで。距離の余裕は丸め・始点変位への実装上の対策で、任意スケールでの有限精度保証はない。頂点走査はCPU構築時のみでGPU計時外。
- --room-opaque は従来の PREFER_FAST_TRACE を保ってBLAS構築時に VK_GEOMETRY_OPAQUE_BIT_KHR を設定。短距離の影はレイ側の NoOpaque 指定を維持。両オプションは静的な単一メッシュの室内移動試験用。既定は両方無効。アルファ判定や動的変形には適用しない。
- 構築は通常・不透明・不透明・通常の4起動。各起動で探索上限なしとありを同じASで32対測定。先頭2対は別に除外。各値は6視点のGPU常駐描画平均、3840×2160固定格子を2×2縮小するフルHD 4 spp相当、間接1バウンス。転送、縮小、表示、AS構築を除く。時間の集約によって単一視点の遅延は特定できない。[サブ研究118](https://github.com/lagmajin/rendering-research-sub1/tree/d4d7be1/experiments/rendering/118-pool-time)と proof 44、optimization 41、Issue 22 の区間観測の議論を確認。疎な停止の復元は試していない。
- ハードウェアBVH内部の訪問数は未計測。既にルートの箱で範囲が絞られ、レイ側でも多くが不透明指定のため、上限や構築フラグの変更が探索仕事量を減らすとは限らない。

[生データ](measurements/room-bounds.json)。各構築方式64対。Kitchenは起動別の基準中央値が5.63〜7.56 msと二群に分かれたため、表は全バッチの算術平均と、同一起動内の対時間比の中央値を併記。AS構築は2回のGPU時間の平均。

|室内|構築|R|上限なし→あり ms|対短縮率|ありP95 ms|AS構築 ms|
|---|---|---:|---:|---:|---:|---:|
|Kitchen|通常|9|6.504→6.538|−0.10%|7.514|12.158|
|Kitchen|不透明|9|6.700→6.691|−0.09%|7.643|5.699|
|Bathroom|通常|6|6.063→6.164|−0.24%|6.303|3.046|
|Bathroom|不透明|6|5.939→5.933|+0.14%|6.079|2.961|

各構築方式で上限ありの各室6画像が保存済み基準HDRとSHA-256一致。計24照合。上限ありで5 ms以内のバッチはゼロ。KitchenのAS構築は通常12.93/11.39 ms、不透明5.32/6.08 msと短縮したが、起動間の変動が大きく描画改善の根拠にはできない。両設定とも実験限定。CPU、DXR、Mitsubaは今回再測定していない。
