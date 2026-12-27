# CPU BVH 構築キャッシュを球の多い scene で測る

## 疑問

`--cache-build` は BVH 構築中の primitive bounds と center を一時保存し、分割探索中に再利用する。既存の mesh 比較に続き、sphere の多い scene でも構築時間の節約と一時メモリを測った。

## 比較条件

Intel Core i7-13700KF、Clang 22.1.3、Release。規則的な3D格子に並べた 50,000 sphere の 3.34 MB 合成 `.rt` scene。`--sah --avx2 --compact8 --workers 1` を固定し、`--cache-build` のみを切り替えて21組交互に実行。測定値は BVH 構築の `build_ms`。PFM の SHA-256 は両方式とも `4F93BCEFF43A46A086454E9A50745A497B39CD27E8A694F617A5C934FE3ED3EB` で一致した。

| 指標 | cache off | cache on | 差 |
| --- | ---: | ---: | ---: |
| build time 中央値 | 31.554 ms | 26.603 ms | 15.7% 減 |
| paired time 比中央値 | — | 0.846 | 15.4% 減 |
| bounds evaluations | 2,819,762 | 50,000 | 98.2% 減 |
| scratch bytes | 0 | 3,600,000 B | 3.6 MB 増 |

21組すべてで cache on の構築時間が短かった。32×32、2 spp の追加描画でも PFM は一致した。1回の追加描画では build 35.13→28.28 ms、render 7.25→5.36 ms だったが、描画時間は反復数が少なく高速化根拠にしない。

## 判断

この sphere-heavy 条件では bounds/center の再計算回避が一時配列の 3.6 MB を上回り、構築時間を短縮した。これは任意の scene サイズで既定にすべきという意味ではない。小さい scene、少ない SAH 再評価、メモリ制約が厳しい場合はキャッシュの費用が利益を上回りうる。異なる primitive 構成や CPU は未検証。
