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

## UVと照明を取り込んだ試写

同じ配布ファイルで以下を実行する。変換先にはOBJ、MaterialX、PFMも作成するため、専用の空きディレクトリを使う。

```powershell
& $bpy experiments/renderer-performance/blender_geometry.py "$dir/main.blend" "$dir/probe/mapped.rt" --classroom
python experiments/renderer-performance/classroom_vk.py "$dir/probe/mapped.rt" out/compactroom/mapped64.png --frames 64 --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe
```

黒板、地図、掲示物、机、床、革など16材質、61,594三角形にUVと線形画像を取り込んだ。画像は長辺2048以内になるよう整数間隔で間引く。木材はニスモデルを使用。天井灯6個の発光外観と照明を分け、窓と廊下の2面と黒板灯を元メッシュの境界に沿った面光源に変換した。計9灯。光量、色、木材の係数は試写用に調整した。元の太陽光、複雑なノード、被写界深度、色管理は未再現。

roomdense の GPU 時間は32 sppで最後の3回が507.461、516.238、521.726 ms。従来の簡略版369.206 msより約40%重い。64 sppで1170.49、1158.81、1160.131 ms。CPU OIDN 2.5.1のフィルター実行は521.978 msで、初期化、画像入出力、表示変換は別。Cyclesの7.711秒は保存までの時間で、直接比較できない。
