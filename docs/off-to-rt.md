# OFF モデルの読み込み

`python tools/off_to_rt.py model.off model.rt` は ASCII OFF / COFF / NOFF を自動カメラ付きシーンへ変換します。`--format obj` は NOFF の頂点法線を保持します。`--shapes-only` は三角形行のみ出力します。`--scale` と `--translate X Y Z` で変換できます。既存出力の置換には `--force` が必要で、入力ファイル自身は上書きしません。

COFFの頂点色と面色は検証しますが出力では保持せず警告します。NOFF法線を `.rt` に変換した場合も警告します。凸・平面ポリゴンを三角形化し、凹・非平面・自己交差・退化面は拒否します。バイナリOFFやUVには対応しません。入力は64 MiB、10万頂点・10万面・50万面インデックスまでです。
