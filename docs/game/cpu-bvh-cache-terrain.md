# CPU BVH 構築キャッシュを高密度 terrain mesh で測る

## 比較条件

50,000 sphere に続き、UV を持つ高さ変化つき terrain mesh で `--cache-build` の構築費用を確認した。mesh は 256×256 cell、131,072 triangle、257×257 の共有頂点格子、OBJ 9.10 MB。Intel Core i7-13700KF、Clang 22.1.3 Release。`--sah --avx2 --compact8 --workers 1` を固定し、cache off/on を交互に15組実行した。

| 指標 | cache off | cache on | 変化 |
| --- | ---: | ---: | ---: |
| BVH build 中央値 | 96.122 ms | 71.612 ms | 25.5% 減 |
| paired 比中央値 | — | 0.749 | 25.1% 減 |
| bounds evaluations | 8,041,696 | 131,072 | 98.4% 減 |
| build scratch | 0 B | 9,437,184 B | 9.44 MB 増 |

15組すべてで cache on の build が短かった。32×32、2 spp、depth 2 の別描画では PFM SHA-256 が両版 `FC1188F85F699976BDD7793F21C1FCDE5E189D226B1AEBB66228DE9283CA4982` で一致した。単一描画の build 116.79→87.75 ms、render 2.228→2.178 ms は同じ出力の確認用で、render 時間の効果とは判断しない。

## 判断

この高密度 triangle scene では cache が構築時の bounds 再計算を減らし、9.44 MB の一時領域と引き換えに build を短縮した。前の 50,000 sphere 条件と合わせて二つの primitive 構成で同じ傾向を観測したが、別CPUやメモリ制約下の優位性、常駐 traversal の時間短縮は未確認。
