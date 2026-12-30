# #130 中国語資料の先頭5件とKitchen試験

- [CN-01](https://www.jcad.cn/article/doi/10.3724/SP.J.1089.2023.19490) は光源候補の時空間再利用。既存のRISと#126の光源分布を合わせた場合の再接続後の可視性・PDF検証が未完で保留。
- [CN-02](https://www.jcad.cn/cn/article/pdf/preview/10.3724/SP.J.1089.2022.18837.pdf) の局所平均勾配による再配分をオフラインで部分試験。勾配領域の画像再構成は含まない。
- [CN-03](https://www.jcad.cn/cn/article/2015/12) のMIC上の4ノードSIMD交差はハードウェアBVH内部に適用できない。
- [CN-04](https://www.jcad.cn/cn/article/pdf/preview/10.3724/SP.J.1089.2018.16388.pdf) は動的構築候補。静止Kitchenの常駐描画では再構築しないため未試験。
- [CN-05](https://www.zte.com.cn/content/dam/zte-site/res-www-zte-com-cn/mediares/magazine/publication/com_cn/pdf/2024S1-update.pdf#page=60) の経路分岐による待ちに着目。既存Wavefrontとは別にキュー転送なしで画素の近接性を変える独自案を試した。原論文の分割カーネルの再現ではない。

## 局所勾配

experiments/renderer-performance/gradient130.py で#126修正後のVulkan 320×180、面16・間接16・深度2の3枚を交代で先行標本とした。輝度またはlog1p輝度の上下左右との絶対差平均で上位半数に追加2ブロックを割り当てる。平均2ブロックを維持。均等は先行＋別の1枚の2通りのMSE平均。64×64・64フレーム参照に対する[結果](measurements/kitchen-gradient-130.jsonl)は均等0.023934、線形0.018227、対数0.018216。約24%低下。先行標本の再使用による選択バイアスがあり、面乱数だけが異なる。GPU選別費や独立経路での時間短縮は未確認。

## 画素割り当て

experiments/renderer-performance/lane130.py を専用のReleaseビルドで単独実行。DXRは実験中のみビルド済みpolicyファイルを退避し終了時に復元する。RTX 4070 Ti、Kitchen 1920×1080、4 spp、深度4、静止、transport policy。Vulkanは面4、間接4、MIS、offset-origin。実装間の光輸送条件は異なり各API内で比較。順序01233210、毎起動4回ウォームアップ後32回の常駐trace、別途viewで画像取得。[生データ](measurements/kitchen-lane-130.jsonl)に初期化を含むreadyまでの秒数も記録。数値はGPU msの中央値 / P95 / P99。

|RT_LANE_ORDER|DXR|Vulkan|
|---|---|---|
|未定義|18.542 / 20.611 / 20.868|13.910 / 15.351 / 29.873|
|1 転置|18.231 / 19.867 / 20.414|13.857 / 23.801 / 24.723|
|2 2×2順|18.305 / 20.282 / 20.803|13.992 / 15.055 / 15.228|
|3 蛇行|18.391 / 19.832 / 20.441|13.904 / 14.953 / 15.258|

8×8内でビットを置換する全単射。画素IDから乱数を作る通常の独立経路限定。全16枚がAPI別の基準PFMとSHA256一致。DXR転置は中央値1.68%減だが往路は18.532→18.500、復路18.562→18.185。Vulkan転置のP95は悪化。2起動ずつで裾や負荷変動の分離には不足。既定無効。可変グループ、間接キュー、履歴、VRAM、他シーン、移動時、併用効果は未検証。sub1 0c6e1a75から変更なし。CN-06以降は別試験。
