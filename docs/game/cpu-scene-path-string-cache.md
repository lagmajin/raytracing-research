# CPU シーン読み込みで source path 文字列を再利用

## 変更

`.rt` scene の各行を読むたびに、現在の `SceneSource` の `fs::path` を `string()` へ変換していた。相対 include や asset の基準パスは同じ source file の間は変わらないため、`SceneSource` 作成時に文字列を一度だけ保持し、行ごとの処理で参照するようにした。include を開くたびに新しい source 用の文字列を作る。

## 比較

Intel Core i7-13700KF、Clang 22.1.3、Release。変更前 `5e5f3a7` と候補を別々にビルドし、50,000 個の sphere primitive を列挙した 2.15 MB の合成 `.rt` scene を同じ seed で実行した。1×1、1 spp、depth 1、旧版と候補を交互に11組測定。外部 wall time は scene 読み込み、BVH 構築、描画、出力、プロセス起動を含む。

| 指標 | 旧版 | 候補 | 候補/旧版 |
| --- | ---: | ---: | ---: |
| wall time 中央値 | 144.73 ms | 129.01 ms | 0.891 |
| ペア比の中央値 | — | — | 0.890 |

生成 PFM は SHA-256 `4F93BCEFF43A46A086454E9A50745A497B39CD27E8A694F617A5C934FE3ED3EB` で一致。`rt_tests` と `scene_include_cpu` は両版で pass し、include と相対 asset 解決の回帰は見られなかった。

この場面は合成の規則的な球配置であり、測定は scene parser 単体ではない。既存の小さい scene や別 CPU で同じ短縮率になるとは限らない。
