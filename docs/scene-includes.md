# .rt シーンを分割して読み込む

`include file.rt` は、その行の位置へ別の .rt ファイルを読み込む。材質名、カメラ、サイズ、形状は展開順に共有する。読み込む側の材質を後のファイルで使う場合は、先に材質を定義する。

```text
size 320 240
camera 0 1 5  0 1 0  0 1 0  40
include assets/materials.rt
include assets/geometry.rt
```

インクルードする .rt ファイル、OBJ、MaterialX、PFM、配光ファイルの相対パスは、それぞれの行が書かれた .rt ファイルのディレクトリを基準に解決する。例えば `assets/geometry.rt` 内の `obj red mesh.obj` は `assets/mesh.obj` を参照する。

入れ子はルートを含む最大64ファイル。現在展開中のファイルへの循環参照、存在しないファイル、余分な引数はエラーにし、読み込み元のファイルと行番号を示す。既存の単一ファイル形式はそのまま使える。

CPUとDXRは同じC++ローダーを使う。Mitsuba参照用の `tools/reference.py` も対応し、同じ順序でインクルードを展開する。ただし参照変換そのものの対応範囲は従来どおりで、OBJやテクスチャなど、参照変換が未対応のコマンドをこの機能によって新たに扱えるわけではない。ターンテーブルツールは現在、トップレベルの .rt にあるcamera行を対象とする。

PFM以外の8-bit画像は [image_to_pfm](image-to-pfm.md) で線形テクスチャへ変換できる。PLYの法線・UVを取り込む方法は [PLY変換](ply-to-rt.md) を参照。静的な入力確認には [シーン診断](scene-check.md) がある。
