# STL モデルの読み込み

`tools/stl_to_rt.py` は ASCII STL と little-endian binary STL を `.rt` の三角形に変換します。標準ライブラリのみで動作します。

```powershell
python tools/stl_to_rt.py part.stl part.rt --material model --scale 0.01 --translate 0 0 0
python tools/stl_to_rt.py part.stl - --shapes-only --material existing_material
```

既定ではカメラ・一様 diffuse 材質・面光源を含むシーンを生成します。`--size WIDTH HEIGHT` と `--color R G B` を指定でき、`--shapes-only` は三角形行のみを出力します。既存ファイルの置換には `--force` が必要です。入力ファイル自体への出力は禁止し、変換失敗時に出力は変更しません。

頂点順序を保持し、`--scale` による正の一様倍率の後に `--translate` を適用します。面法線は有限値であることを検査しますが、出力では頂点から計算した幾何法線を使います。STL の一般的な色拡張を含む binary facet attribute は変換せず、非ゼロなら警告します。材質、UV、テクスチャは STL から移せません。DXR float32 で三角形が潰れる可能性や頂点誤差が大きい場合も警告します。

三角形の退化・NaN/Inf・切断・余剰データを拒否します。ASCII は単一 solid と標準的な facet/outer loop/vertex/endloop/endfacet の行構造を受け入れます。binary は80バイトのヘッダー、little-endianの面数と50バイト固定レコードを受け付け、ヘッダーが `solid` で始まってもファイル長が一致すれば binary と判定します。上限は100,000面、入力ファイル64 MiBです。

CPU と、指定すれば DXR の実描画を含むテスト:

```powershell
python tests/stl_to_rt_cli.py build/rt_render.exe build/rt_dxr.exe
```
