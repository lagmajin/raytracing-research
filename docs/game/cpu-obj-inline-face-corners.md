# CPU OBJ 三角形の角点をインライン保持

## 疑問と変更

OBJ の各 `f` 行を読むたびに、角点用 `std::vector` を空で作っていた。普通の三角形でも角点を3回 push するため、毎 face の一時 vector に動的容量が必要になる。角点3個までは `std::array` に置き、4角以上の polygon だけ vector にコピーして後続を保存するようにした。OBJ polygon の fan triangulation、UV、法線、参照エラー処理は同じ。

これは scene/asset 読み込みのCPU費用を対象にした変更で、並列I/Oは追加しない。比較時間は OBJ 読み込み、BVH 構築、1画素レンダー、プロセス起動をまとめた外部経過時間であり、パーサ単体の時間ではない。

## 比較

Intel Core i7-13700KF、Clang 22.1.3、Release。変更前 `39fbd72` の別ビルドと候補を交互に実行した。合成OBJは3頂点を共有する同じ三角形を250,000 face、2.25 MB。1×1、1 spp、seed 42、depth 1 で21組を測った。

| OBJ face 数 | 旧版中央値 | 候補中央値 | 候補/旧版 |
| ---: | ---: | ---: | ---: |
| 80,000 | 111.63 ms | 107.06 ms | 0.959 |
| 250,000 | 327.31 ms | 300.89 ms | 0.919 |

250,000 face の PFM は両版の SHA-256 が `4F93BCEFF43A46A086454E9A50745A497B39CD27E8A694F617A5C934FE3ED3EB` で一致。5角の OBJ polygon に UV と法線を付けた別シーンも PFM が一致した。測定は合成の同一形状を大量に並べる条件であり、実物の異なる大規模 asset やパーサ単体での短縮率は未確認。

`rt_tests` と `check_rt_scene_cli` は pass。通常の triangle face では角点の一時 heap vector を避けられる一方、4角以上では既存と同様に動的領域が必要。
