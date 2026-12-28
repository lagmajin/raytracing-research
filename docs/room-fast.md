# 移動中の室内プレビューで影の判定を軽くする

[前回](room-connections.md)と同じVulkan全追跡の roomopenings を基準に、roomfast を任意選択にした。三角形ごとの遮蔽表も視点間キャッシュも使わない。開口部判定と短い影線分の自己交差・光源端点処理は維持する。

- RT_MATCHED_CENTER の chooseBudget は1を返し、間接頂点も各灯1点。したがって両方とも j=0 のシフトそのものを使える。23ビット乱数の最大値でも半ビン加算後は 1−2⁻²⁴ で fract は不要。画素あたりのサンプル数とは別の話。
- 光源ループに展開を指示し、通常の不透明な影線分と短い線分の探索開始を既存の RT_SHARED_QUERY で共有した。SPIR-V全体で OpBitReverse は2→1、OpRayQueryInitializeKHR は7→6。実行レイ数やネイティブ命令の削減率を表す数字ではない。
- Kitchenの探索試験では終端材質の早期判定と幅32/8/16の組み合わせで時間比の中央値が1.004/1.004/1.015。受光面の向きの判定を直接光関数の先頭に移した試作では最終HDRが不一致。差の原因は未同定で、いずれも不採用。

## 再現と判定

Windows、RTX 4070 Ti、621.47、Release。rt_projected_vk と rt_nri_vk_gbuffer_probe を build-hybrid-preview-vulkan に構築し、python experiments/renderer-performance/room_fast.py を実行。1バウンス、3840×2160の固定格子を2×2縮小してフルHD 4 spp。横移動6視点を連続描画した常駐GPU時間を6で割り、34対から先頭2対を除外。2対ごとに先行順をランダム化して反転。読み戻し、縮小、表示、初期構築は時間外。別途、終端視点を巡回して[基準](measurements/room-connections-vulkan-check.json)と縮小前の線形HDRを照合する。

[サブ研究117](https://github.com/lagmajin/rendering-research-sub1/tree/4228bcc/experiments/rendering/117-passive-factors)と関連する proof 43、optimization 40 を確認。未実行側の遅延を補完せず、両方式を毎対実行して順序も保存した。生平均の統計的な保証はしない。

[実測と照合用ハッシュ](measurements/room-fast.json)。各室6視点すべてSHA-256一致、対基準RMSE 0。短縮率は対ごとの時間比の中央値。P95と5 ms以内の数は個別フレームではなく6視点平均で集計した。

|室内|基準→候補の中央値 ms|対短縮率|候補fps|P95 ms|5 ms以内|開口検出 ms|
|---|---:|---:|---:|---:|---:|---:|
|Bathroom|4.370→4.360|0.37%|229.3|4.572|32/32|9.08|
|Kitchen|5.632→5.578|0.73%|179.3|5.729|0/32|24.34|

候補先行と基準先行の平均短縮はBathroomで37/17 µs、Kitchenで70/30 µs。両順序で符号は同じだが差は小さく、候補探索にもKitchenを使った。既定は維持。Kitchenの中央値からさらに約10.4%の時間削減が必要。
