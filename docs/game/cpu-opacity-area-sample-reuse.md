# CPU opacity 判定と面光源サンプル点の共有候補

## 候補

直接光で opacity map を持つ三角形または四角形の発光面をサンプルすると、先に opacity 判定用の UV を作る。三角形ではこの時 `sqrt(areaR1)` と重心座標 `a,b` を計算する。その後 `sampleArea` が同じ乱数から同じ平方根と重心座標を再計算する。opacity 判定用に得た点をそのまま直接光サンプル点として使えば、三角形では平方根を1回省ける。四角形でも座標の積和を共有できる。opacity map のない通常経路と球光源には影響しない。

## 比較

旧版 `d9fc497` と候補を別々の Clang 22.1.3 Release ビルドで比較した。CPU は Intel Core i7-13700KF。2×2 の不透明 PFM map を持つ三角形面光源の小さな専用シーンを使い、64×64、24 spp、seed 42、depth 5、AVX2、compact8、1 worker、uniform light sampling、resident 3 を固定した。旧版と候補を交互に9回描画した。

PFM の SHA-256 は両方 `DC684DC4809F85376CD4B24FB4E2BC414A53D464435A90F88C17494302A3D75F` で一致した。描画時間中央値は旧版 43.00 ms、候補 44.84 ms、候補/旧版は1.043。短い測定で改善は確認できず、変更は採用しなかった。

候補ビルド後に元のコードへ戻した状態で `rt_tests` と `light_tree` は pass。結果は opacity 付き三角形発光面の合成シーンに限られ、他の CPU や実素材での性能は未検証。
