# DXF 3DFACE 入力

`python tools/dxf_to_rt.py model.dxf model.rt` で ASCII DXF の `ENTITIES` 内の `3DFACE` を `.rt` に変換します。出力はカメラ・面光源付きです。`--shapes-only`、`--material`、`--scale`、`--translate X Y Z`、`--size W H`、`--color R G B` を指定できます。上書きには `--force` が必要です。

三角形と凸で平面の四角形に対応します。第4点が第3点と同一なら三角形として扱います。他のエンティティ（INSERT、POLYLINE等）、binary DXFは未対応で拒否します。レイヤー、材質、色や法線は変換しません。最大10万面、入力は64 MiBまでです。DXR float32 の精度低下は警告します。

`python tests/dxf_to_rt_cli.py build/rt_render.exe build/rt_dxr.exe` でCPU・DXR描画を検証できます。
