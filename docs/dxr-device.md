# DXR 2.0 で分類結果の読み戻しを省く

Windows、RTX 4070 Ti、621.47、Agility Preview 722、Release。
`cmake --build out/build722 --config Release --target rt_dxr_agility` の後に
`python experiments/renderer-performance/dxr_mixed.py 3 --device`。
Kitchen 1920×1080、dynamic と tiled は 512²、球 128×64 を 1/256 移動。変形する三角形の連続更新は未検証。
2 spp、seed 42、深度 4。別プロセスで順・逆・順の各3回、表は中央値。
[全測定](measurements/dxr-device.json) に固定幅512の先行試験も収録。別試行間の負荷は統制していない。

- fine は CPU 高精度混合の `--mixed-clas-fine`。gpu はさらに `--gpu-quant` を付け、分類をCPUへ戻す。
- device は fine に `--device-clas`。CPU は元頂点、発光面を保護するマスクとトポロジを供給し、バッチを記録する。GPU が薄面・範囲を判定し、対象のみ格子に丸め、間接引数を生成して CLAS を構築する。分類用の追加フェンスと読み戻しはない。GPU 内の依存バリアと最終完了待ちは残る。
- positions は device に `--object-positions` を追加。SM 6.10 の頂点取得と併用した。
- 2 形式の明示アドレスキューに振り分けた試作は tiled で174画素差、Kitchen で黒画像となり破棄。原因未確定。採用した実験経路は COMPRESSED1 と同じ格子の値を一時 FP32 で渡す。ハードウェアへの圧縮入力は従来の fine / gpu に限る。device の mixed_clusters=-1 は未取得、packed_bytes=0 は圧縮列なし。
- 1クラスタ42面。大規模時は384〜512件の範囲で末尾の空きを最小化。同数なら大きな幅を優先。Kitchen 34,365件では512×68から435×79に変わり、391枠を省く代わりに11バッチ増える。

## 実測

時間は ms。準備は triangle_upload_ms で、gpu の分類同期を含む。GPU 合計は各試行の分類＋AS構築のみ。device の分類は構築に含まれる。準備と GPU 合計は重複するため加算不可。更新と描画は別記。VRAM は DXGI ローカル使用量の観測最大値を試行ごとに集計。瞬間最大や共有メモリ、起動から保存までの時間は評価していない。

|シーン|方式|準備|GPU 合計|更新|描画|VRAM MiB|
|---|---|---:|---:|---:|---:|---:|
|tiled|fine|0.306|0.539|0.263|1.273|88.922|
|tiled|gpu|2.816|0.548|0.263|1.268|88.930|
|tiled|device|0.147|0.503|0.266|1.263|89.359|
|tiled|positions|0.146|0.505|0.268|1.194|89.359|
|dynamic|fine|0.117|0.394|0.268|1.239|88.328|
|dynamic|gpu|2.990|0.410|0.306|1.459|88.332|
|dynamic|device|0.140|0.419|0.261|1.237|88.332|
|dynamic|positions|0.138|0.418|0.270|1.165|88.332|
|kitchen|fine|28.051|14.259|0.000|19.197|656.188|
|kitchen|gpu|27.517|34.629|0.000|18.607|657.820|
|kitchen|device|16.861|24.984|0.000|17.842|656.812|
|kitchen|positions|15.581|25.043|0.000|20.580|656.812|

全試行で各シーンの fine 初回と線形 RGB が一致。元の非量子化形状との一致や分類閾値近傍の一致は保証しない。固定幅の Kitchen positions で描画 111.175 ms の外れ値を観測。少数試行で安定性は判定できない。全方式とも既定は変更しない。

参照確認時の sub1 は 340dba61（MG-CG）。今回の構築経路への移植なし。
Kitchen の gpu 比で device は準備が38.7%、GPU 分類＋構築が27.9%短縮し、ローカル使用量は約1 MiB 減った。fine 比では構築が10.725 ms増え、準備の短縮分に近い。positions の併用で小規模2シーンの描画は約6%短縮したが Kitchen は悪化した。固定幅の device は構築22.831 ms、658.813 MiB。幅調整後は約2 MiB節約できたが構築短縮は確認できない。

[構築方式と頂点取得の組み合わせ・自動選択](dxr-combo.md)
