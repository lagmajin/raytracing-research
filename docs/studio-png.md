# Junkshop Studio の常駐CUDA現像と非同期PNG出力

[従来の常駐描画](studio-baseline.md)と同じ normal.rt、1920×1080、適応上限12/48 spp、深度4、GLASS・NORMAL・NTC quality・INDIRECT・LUT・NATIVE。Windows Release、RTX 4070 Ti、621.47。CPUとGPUは後処理の区別で、どちらもGPU描画。

## 保存完了まで

Studio起動後に1枚保存してから単発3枚の中央値を測定。Studioへの描画要求からPNGファイルを閉じるまでの壁時計で、OSのディスクキャッシュの永続化は待たない。従来はBlender 4.3を常駐させ、PFM出力、CPU oidnDenoise 2.5.1の起動と中間ファイル、Blender現像・PNG保存を含めた。新方式は共有メモリとCUDA版OIDN、CUDA Filmic、OpenCV PNG圧縮レベル1。実装・圧縮条件全体の差。GPU版のサービス準備3.61〜7.23秒や初回JITは中央値に含めない。連続欄は4件投入から全保存完了までを4で割った値。誤差は同じAPIとsppで従来のRGB8画像と比較。過去の同設定PNGとも照合した。

|API|spp|従来 ms|今回 ms|倍率|連続 ms/枚|MAE|最大差|
|---|---:|---:|---:|---:|---:|---:|---:|
|DXR|12|1518.91|512.62|2.96|453.74|0.3299|2|
|DXR|48|2586.35|1612.21|1.60|1545.88|0.3286|1|
|Vulkan|12|1458.46|409.46|3.56|351.55|0.3309|1|
|Vulkan|48|2200.88|1213.33|1.81|1140.16|0.3289|2|

[各フレームの記録](measurements/studio-png.json)。単発各段中央値、ms。描画はAPIのGPU時刻、upload〜downloadはCUDAイベント、PNGはCPU壁時計。初回コピー、API待ち、共有メモリへのコピー等は下表の外で、上表の合計に含む。

|条件|描画|upload・整形|OIDN|Filmic|download|PNG|
|---|---:|---:|---:|---:|---:|---:|
|DXR 12|388.311|1.683|13.764|0.042|0.263|95.458|
|DXR 48|1486.350|1.652|13.946|0.043|0.263|91.628|
|Vulkan 12|282.738|1.680|13.586|0.043|0.265|95.848|
|Vulkan 48|1092.803|1.700|13.772|0.042|0.263|90.949|

## 適用範囲

StudioPNG.submit は保存完了を示すFutureを返す。単一の描画ワーカーで既存の同期読み戻しを行い、Win32共有メモリ経由でRGBA32Fを受け取る。レンダラー自体のフェンス待ちは残り、グラフィックスAPIとCUDAの直接VRAM共有ではない。CUDAストリーム内で転送、OIDN、色変換、固定ホストメモリへの非同期RGB8読み戻しを順序付ける。2組のバッファでPNG保存と次の要求を重ねる。4枚の画素一致を検証。通常のPFM経路は変更なし。

Junkshopの黒点・白点、EV−1、Blender 4.3 Filmic Medium High Contrast専用。33³の四面体補間と4096点のコントラスト曲線を使う。任意のOCIO設定には未対応。丸めや推論精度による差を許容できるプレビュー用に採用。線形HDRやビット一致が必要な用途は元の経路を使う。PFMをファイル上の行順のままOIDNに渡すと、Vulkan 12の表示最大差は44だった。CPU版のデコードと同じ上からの行順で推論し1まで下がった。

## 再現

既存のDXR/Vulkan Releaseホストを再ビルドし、Python環境にNumPy、Pillow、CuPy CUDA 12、OpenCV、別環境にbpy 4.3を用意。入力とBlenderのLUTは別途用意する。ベンチのファイル名は固定なので専用出力先を使う。

~~~powershell
$e='experiments/renderer-performance'
$bin='out/oidn251/oidn-2.5.1.x64.windows/bin'
$scene='out/interiors/studio/normal.rt'
$lut='out/bevel-env/Lib/site-packages/bpy/4.3/datafiles/colormanagement/filmic'
python "$e/bench_studio_cpu_png.py" out/bevel-env/Scripts/python.exe out/junk-data/junkshop/main.blend "$bin/oidnDenoise.exe" $scene out/junk-cpu
python "$e/bench_studio_png.py" $scene "$bin/OpenImageDenoise.dll" $lut out/junk-cpu out/junk-gpu
~~~
