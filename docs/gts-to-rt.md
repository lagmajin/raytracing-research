# GTS 三角形メッシュ入力

`python tools/gts_to_rt.py mesh.gts mesh.rt` で ASCII GTS の頂点・辺・三角形を `.rt` に変換します。出力にはカメラと面光源が含まれます。`--shapes-only`、`--material`、`--scale`、`--translate X Y Z`、`--size W H`、`--color R G B` を指定できます。上書きには `--force` が必要です。

各面は辺の1始まりインデックスを3つ指定し、先頭2辺の共有点を中央頂点として向きを決定します。3辺が三角形を作らない入力や退化面、GTSの追加属性・拡張クラスは拒否します。頂点・面は各10万、辺は30万、入力は64 MiBまでです。DXR float32 の精度低下は警告します。

`python tests/gts_to_rt_cli.py build/rt_render.exe build/rt_dxr.exe` でCPU・DXR実描画を確認できます。
