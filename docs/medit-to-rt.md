# Medit ASCII メッシュの読み込み

`python tools/medit_to_rt.py model.mesh scene.rt` で三角形・四角形の表面を描画可能なシーンへ変換します。Python標準ライブラリのみ必要です。`--size 640 400`、`--material name` を指定でき、既存出力の上書きには `--force` が必要です。

`MeshVersionFormatted 1/2`、`Dimension 3`、`Vertices`、`Triangles`、`Quadrilaterals`、`End` を受け付けます。面番号は1始まりです。頂点や面の reference は材質に変換せず、非ゼロの場合は警告します。四角形は検証後に三角形へ分割します。体積要素、その他の属性セクション、バイナリ `.meshb`、2D はエラーになります。64 MiB、頂点と面それぞれ10万個までです。
