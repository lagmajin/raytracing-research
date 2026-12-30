# DXR 2.0 プレビューの追加 4 経路

RTX 4070 Ti、621.47、Agility 1.722.1-preview、Release、SM 6.10。通常の tier 表示は 1.2、実験機能と ClustersAndPTLASSupported を有効にした。通常ビルドへの既定変更なし。

~~~powershell
cmake --build out/build722 --config Release --target rt_dxr_agility
python experiments/renderer-performance/dxr_four.py 3
~~~

[既存のセットアップ](dxr2.md)。Kitchen の変換済みデータが必要。各起動 2 spp、seed 42、深度 4。3 回の GPU timestamp 中央値、単位 ms。VRAM は RT_STUDIO_TIMING の submit / complete 等で取得したプロセスの DXGI LOCAL CurrentUsage の観測最大値を各回求めた中央値（MiB）。真のピークや専有 AS サイズではない。画像は同一シーンの通常 CLAS の線形 RGB PFM と比較。[生データ](measurements/dxr-four.json)。

|Kitchen 1920×1080|AS 構築|描画|VRAM|RMSE|
|---|---:|---:|---:|---:|
|CLAS|19.794|17.788|658.50|0|
|COMPRESSED1|11.135|17.675|765.88|0.12961|
|CLAS 移動込み|19.570|17.804|798.06|0|
|TriangleObjectPositions|19.588|18.595|658.50|0|

|動的 512×512|AS 構築|更新|描画|VRAM|RMSE|
|---|---:|---:|---:|---:|---:|
|CLAS + TLAS|0.413|0.290|1.977|88.33|0|
|COMPRESSED1|0.410|0.270|1.236|88.33|0.02646|
|CLAS 移動込み|0.434|0.272|1.499|88.34|0|
|TriangleObjectPositions|0.422|0.298|1.672|88.33|0|
|PTLAS 個別|0.580|0.259|1.619|91.13|0|
|PTLAS 区画|0.554|0.122|1.609|91.38|0|

- --translate-partitions は --sphere-grid 128 64 --move-spheres 0.00390625 で 16,384 個のうち 8,192 個を移動。64 個ずつの 128 区画を更新する。WRITE_INSTANCE と比べて引数は 851,968 → 2,048 B、PTLAS 要求量は 4,461,952 → 4,724,224 B。全画素一致で更新中央値が約 53% 短縮。単発の完全区画移動で選択採用。部分区画は明示エラー（32×32 の 1 行で確認）、通常の --ptlas で個別更新可能。静的 Kitchen には該当更新がない。
- --compressed1 は全 CLAS で共通の 2 のべきの格子を使用し、位置ごとに 16 bit × 3 と区画別ヘッダを送る。Kitchen の展開済み頂点入力 103,917,168 → 52,370,964 B。AS 予約容量は減らず、CPU エンコードは GPU タイマー外。光源のサンプル位置を元の座標に残すと RMSE が Kitchen 0.695、動的 0.183 になった。発光面の基点と辺を量子化後の頂点に合わせても、それぞれ 1,185,823、238,008 画素に差。細部の退化もありうるため実験限定。
- --move-clas は暗黙の宛先に密詰め移動し、新アドレスで Cluster BLAS を構築。MOVE の結果サイズ照会は仕様上ゼロ。元の 145,157,760 B を上限として別領域を確保するため、実行中の使用量は増す。通常 BLAS のような圧縮コピーや移動先の余剰領域の解放はしていない。静的シーンでの利益なし。
- --object-positions は CLAS の ALLOW_DATA_ACCESS と CommittedTriangleObjectPositions で幾何法線の向き判定用に三頂点を取得。UV と補間法線は既存バッファ。Kitchen では描画中央値が悪化。動的試験では壁と発光面だけが CLAS で球は手続き型。動的側の差から一般化できない。

CLAS 三方式は実験オプション。圧縮・頂点取得は直接生成用でテンプレートとは併用不可。各機能を単独で比較。初回のシェーダービルド等と一部並行し、Kitchen 圧縮で 91.62 ms など外れ値あり。初回は順方向・逆方向・順方向、発光面補正と CPU の不要な個別更新引数生成の除去後に圧縮と区画移動を再測定して差し替えた。小差の有意性、長時間常駐、別 GPU、Mitsuba への収束、CPU 含む総時間は未検証。sub1 の先頭 286f7942 は求積研究で本件への反映なし。

[Microsoft DXR 2.0 仕様](https://github.com/microsoft/DirectX-Specs/blob/master/d3d/Raytracing2.md)・[RayQuery 仕様](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html)
