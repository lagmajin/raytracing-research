# PLY を `.rt` 三角形へ変換

`tools/ply_to_rt.py` は ASCII、binary little endian、binary big endian の PLY 1.0 を読み、頂点と面を既存の `.rt` 三角形コマンドへ変換する標準ライブラリだけの小さなツールです。PLY の頂点プロパティから `x`, `y`, `z` を名前で探すため、XYZ の並び順は問いません。その他の scalar/list プロパティは読み飛ばします。

```powershell
python tools/ply_to_rt.py input.ply output.rt --material model --scale 0.8 --translate 0 0.2 -1
```

既定では、変換後メッシュの bounds から中心を向くカメラを作り、640×400 の完全なシーンを書きます。材質は既定の中間色 diffuse、キーライトは矩形 area light です。色や画像サイズは `--color R G B`、`--size WIDTH HEIGHT` で指定できます。

出力先がすでにある場合は上書きせずエラーにします。意図して置き換えるときは `--force` を指定します。入力 PLY と出力先に同じファイルを指定することはできません。変換が成功するまでは既存出力を変更せず、完成したファイルだけを一度に置き換えます。

```powershell
python tools/ply_to_rt.py input.ply output.rt --force
```

既存シーンへ形状行だけ足す場合は、出力先を指定して `--shapes-only` を使います。`-` を出力先に指定すれば標準出力へ流せます。

```powershell
python tools/ply_to_rt.py input.ply - --shapes-only --material existing_material
```

三角形はそのまま出力します。四角形と、厳密に凸で平面な n 角形は先頭頂点からの fan で n−2 三角形へ分割します。面インデックス列の末尾に先頭インデックスを一度だけ繰り返す形式は、輪郭の閉じ指定として受け入れて取り除きます。それ以外の重複インデックス、凹形状、非平面形状、一直線の角、範囲外インデックス、NaN/Inf、短いデータや余剰データはエラーにします。頂点数・面数は各10万、合計レコード数は25万、面インデックス総数は50万、面あたり頂点数は10万、要素ごとのプロパティ数は1024、全 scalar 値は2000万、全 list 値は200万が上限です。PLY header 全体は4 MiB、1行は64 KiB、ASCII data 1行は8 MiBまでです。上限を超える入力は拒否します。非三角形の材質・法線などの属性は `.rt` に移しません。

PLY の ASCII `float`/`float32` 座標は binary の IEEE 754 float32 と同じ精度へ丸めてから処理します。`double`/`float64` は binary64 精度を保ちます。ASCII float32 が表現範囲外の場合は拒否します。これにより ASCII と binary の同一メッシュが、座標精度の違いだけで別の `.rt` 頂点になることを防ぎます。

## OBJ へ属性を保持して出力

`.rt` の三角形コマンドには頂点法線やテクスチャ座標を格納する欄がありません。元 PLY のこれらの属性を後段の OBJ 対応ツールで使いたい場合は、同じ変換器で出力形式を `obj` にします。

```powershell
python tools/ply_to_rt.py input.ply model.obj --format obj --scale 0.8 --translate 0 0.2 -1
```

OBJ は位置 (`v`)、法線 (`vn`)、UV (`vt`) と面の参照を出力します。頂点法線は `nx/ny/nz`、`normal_x/y/z`、`normalx/y/z` の完全な組を認識します。頂点UVは `u/v`、`s/t`、`texture_u/v`、`texture_s/t`、`texcoord_u/v`、`texcoord_s/t` の組を認識します。面の `texcoord(s)`、`texture_coordinate(s)`、`uv(s)` list は頂点ごとの2値ペアとして使います。面UVがあれば頂点UVより優先し、OBJの面コーナーごとの参照で保持します。閉じた輪郭として末尾に先頭頂点を重ねた面も、UVリスト末尾に同じペアがある形式なら同時に除去します。

頂点の winding と一様な正スケール・平行移動後の位置は保持します。法線の値は変換せず、UVも数値をそのまま出力します。材質、色、任意のPLYプロパティ、テクスチャ画像ファイルはOBJへ変換しません。法線やUVらしいプロパティがあるのに完全な組を読み取れない場合、属性を黙って捨てずエラーにします。面UV list の値数が面コーナー数×2と一致しない場合も拒否します。OBJ出力では `--shapes-only` は使えません。既定の `.rt` 出力は従来通り属性を持たず、幾何面法線を使います。

自動カメラでは、非常に大きな絶対座標に対してカメラの必要オフセットが丸めで消える場合や過大になる場合にエラーにします。`--translate` でメッシュを原点近くへ移すか、`--shapes-only` を使って既存シーン側の座標系で扱ってください。形状行モードは有限な座標を維持したまま出力します。

`.rt` の数値自体は倍精度で書きますが、DXR の三角形頂点バッファは float32 です。float32 へ丸めると面が潰れる場合、または頂点誤差が三角形の辺の長さの 0.1% を超える場合は stderr に警告します。CPU では形状が残っても DXR では失われたり変形したりする可能性があります。原点から遠いモデルや大きさに対して細部が極端に小さいモデルでは、この警告を無視せず `--translate` で近くへ移してください。

既定の `.rt` 出力で頂点の `nx/ny/nz`、`normal_x/y/z` などの法線、`red/green/blue/alpha` などの色、頂点の `u/v`、`s/t`、`texcoord_*` などの UV、面の `texcoord(s)` プロパティを見つけた場合は stderr に情報を表示します。`.rt` ではこれらの値は読み込み時に検証しますが出力に保持しません。三角形は幾何面法線を使い、元 PLY のテクスチャ座標に沿ったマップ表示はできません。頂点色も per-vertex には移せず、auto-camera シーンでは `--color` の一様色を使います。`--format obj` では上記の対応法線・UVを保持するため、その保持した属性についての「無視した」案内は出ません。属性なしの PLY では案内は出ません。形状行を標準出力へ書く場合も、案内は stderr なのでパイプへ混ざりません。

`--scale` は有限の正の一様倍率です。`--translate X Y Z` は倍率を適用した後に加えます。実描画を含む確認は次のように実行できます。

```powershell
python tests/ply_to_rt_cli.py build/rt_render.exe build/rt_dxr.exe build/rt_aov.exe
```

テストは ASCII と両 endian の合成 PLY、float32 の ASCII/binary 精度一致、float32 範囲外値、大座標の auto-camera と再配置、double 精度の細い形状が DXR float32 で潰れる警告を確認します。閉じた三角形インデックス列の正規化、プロパティ順序、法線・UV・頂点色の案内、OBJでの頂点法線・頂点UV・面UVの保持、凸四角形・五角形の分割と winding も検査します。さらに既知の非デフォルト法線・UVを持つ小さな PLY をOBJへ変換し、C++ の `rt_aov` から得た補間法線・UVが期待範囲に入ることを確認します。同じOBJを参照する `.rt` シーンを `rt_render` と `rt_dxr` で実際に読み込み、32×32 PFMが有限値で出ることも確認します。凹・自己交差・非平面ポリゴン、壊れた header、短い/余剰データの拒否、既存ファイルと入力 PLY の保護、`--force` の成功と失敗時保護も確認します。属性なしの PLY には案内が出ないことも確認します。
