# VRML IndexedFaceSet 入力

`python tools/vrml_to_rt.py mesh.wrl mesh.rt` で限定的な VRML 2.0 静的メッシュを変換します。カメラと面光源を含むシーンが出力されます。`--shapes-only`、`--material`、`--scale`、`--translate X Y Z`、`--size W H`、`--color R G B` を指定できます。上書きには `--force` が必要です。

対応する構造は単一の `Shape { geometry IndexedFaceSet { coord Coordinate { point [...] } coordIndex [...] } }` のみで、各面は `-1` で終端します。凸かつ平面の面を三角形化します。Transform、他ノード、材質、法線、UV、別のフィールド順は未対応として拒否します。頂点・面は各10万、入力は64 MiBまでです。DXR float32 の精度低下は警告します。

`python tests/vrml_to_rt_cli.py build/rt_render.exe build/rt_dxr.exe` でCPU・DXR実描画を確認できます。
