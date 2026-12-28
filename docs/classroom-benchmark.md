# Classroom の初回試写

[Blender Open Data 配布メタデータ](https://opendata.blender.org/benchmarks/metadata/) の Classroom を使用。[アーカイブ](https://download.blender.org/release/BlenderBenchmark2.0/scenes/classroom.tar.bz2) の SHA-256 は 936f0a528f03eba291c67ea87743a0ebde58938fb87471b262721b89b46b875d。アセットと画像はローカルのみ。公式スコアではない。

Windows、RTX 4070 Ti、1920×1080、フレーム1。Blender 4.3.0 の bpy、Cycles OptiX、64 spp、最大8バウンス、適応なし、OptiXデノイズありでシーン読込後の render 呼び出しから PNG 保存まで7.711秒（1回）。ファイル内の自動スクリプト実行は無効化した。

Vulkan の入力試験では評価後メッシュ606,020三角形とカメラを変換した。ビューポート色の拡散材質、黒板の近似色、天井ランプ直下の6枚の矩形光源を使う。レンダー専用のオブジェクト設定、元のノード、テクスチャ、太陽光、DOF、色管理は再現しない。roomdense 32 spp、深度6、デノイズなし。GPU時間は523.155、367.052、369.204、369.773、369.206 ms。最後の3回の中央値369.206 ms。入出力、AS構築と表示は含めない。Cyclesとの速度比や画質差の定量比較には使用しない。

展開した classroom ディレクトリと bpy 環境を指定して以下を実行する。既存の Vulkan ビルドが必要。

```powershell
$dir = 'path/to/classroom'
$bpy = 'out/bevel-env/Scripts/python.exe'
& $bpy experiments/renderer-performance/blender_reference.py "$dir/main.blend" out/compactroom/classroom.png
& $bpy experiments/renderer-performance/blender_geometry.py "$dir/main.blend" "$dir/classroom.rt"
python experiments/renderer-performance/classroom_vk.py "$dir/classroom.rt" out/compactroom/classroom-vk.png
```
