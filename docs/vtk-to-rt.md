# VTK legacy POLYDATA 入力

`python tools/vtk_to_rt.py mesh.vtk mesh.rt` で ASCII VTK legacy の `DATASET POLYDATA`、`POINTS` と `POLYGONS` を `.rt` に変換します。出力はカメラ・面光源付きです。`--shapes-only`、`--material`、`--scale`、`--translate X Y Z`、`--size W H`、`--color R G B` を指定できます。上書きには `--force` が必要です。

凸で平面のポリゴンを三角形化します。binary、他のセル種別、点・面属性は未対応で拒否します。頂点・面は各10万、入力は64 MiBまでです。法線、UV、色は読みません。DXR float32 の精度低下は警告します。

`python tests/vtk_to_rt_cli.py build/rt_render.exe build/rt_dxr.exe` でCPUとDXR描画を検証できます。
