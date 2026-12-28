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

## 太陽光・木材・薄レンズ・Standard 表示

同じ Classroom で --photographic を指定すると、元ファイルのカメラ、ランプ、UVマッピングを利用した近似版を出力する。旧版との比較は64 spp、同じ視点、フルHD、CPU OIDN 2.5.1。出力先のフォルダを分ける。

```powershell
& $bpy experiments/renderer-performance/blender_geometry.py "$dir/main.blend" "$dir/optics/photo.rt" --photographic
python experiments/renderer-performance/classroom_vk.py "$dir/optics/photo.rt" out/compactroom/photo.png --standard --frames 64 --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe
```

- Blenderの太陽方向 (−0.874, 0.0825, −0.479)、角直径約0.030 radを取得。1500単位離した等立体角近似の正方形発光面で代用する。元の発光ノードの強度15をそのまま使うと机の白飛びが増えた。窓を塞いでいた矩形発光面を取り除き、定数の天空光を別に加えた。太陽の強度倍率0.09、色と室内灯の強度は目視と参照画像に合わせた調整値。厳密な平行光、太陽円盤や元のスペクトルではない。
- 床と教卓のニスの粗さと色を変更した。生徒机には木製部分と樹脂の天板があり、元の木製部分は拡散BSDF。3種類のUV変換をインスタンス別に割り振り、天板の拡散・光沢の混合をコート近似した。木目ノードの完全な混合、バンプ、金属の複素屈折率は未再現。時計は透明カバーを省いて文字盤を表示した。
- 25 mm、F2.0833、絞り半径6 mm、6枚羽根。焦点オブジェクトを光軸に射影した距離7.9592 mを使用。各蓄積フレームでCPU版の絞りサンプルを1点だけ共有し、カメラ原点を移動させ、その分だけ前方ベクトルを補正する。焦点面は変えない。少ない標本数では画面全体のぼけに相関が残る。固定カメラ、フルレイ、固定回数のGPU累積専用。
- 元の表示設定はStandard、Lookなし、露出0、ガンマ1。線形HDRのデノイズ後に従来の圧縮曲線を省き、0〜1にクリップしてsRGBに符号化する。OpenColorIOの全設定やディザは再現しない。

GPU時間は813.776、800.237、794.754、799.893、804.014 ms。最後の3回の中央値799.893 ms、別にOIDNのフィルター処理485.589 ms。前回の1160.131 msとは灯数・形状・負荷も異なるため同一条件の高速化率にはしない。画像は縮小せず、Cyclesの64 spp PNGと表示RGB 8 bitの全チャンネルを比較。RMSEは前回38.39、今回38.34でほぼ同じ。手前の天板やピント、窓の変化と、全体の数値改善は分けて評価する。
