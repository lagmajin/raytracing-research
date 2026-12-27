# Bedroom 室内ベンチマーク

[Benedikt Bitterli の配布ページ](https://benedikt-bitterli.me/resources/) 上段の Bedroom（SlykDrako、CC0）を使用。
[初期の比較案](https://github.com/lagmajin/led-research/blob/280ed2a/renderer/bitterli135.md)の入力固定と独立参照を室内シーンに適用。
ZIP はリポジトリに入れない。Python、NumPy、Pillow とビルド済み実行ファイルを使用。
出力先は新規ディレクトリを指定する。初回は自動取得、以降は保存した配布 ZIP を再利用できる。

```powershell
$dxr = 'build-hybrid-preview-dxr/Release/rt_dxr.exe'
python tools/bitterli_benchmark.py --output out/ref --dxr $dxr --size 160 --spp 512 --seed 135 --repeats 1
python tools/bitterli_benchmark.py --archive out/ref/bedroom.zip --output out/paired --cpu build/rt_render.exe --dxr $dxr --size 160 --spp 4 --repeats 3 --reference out/ref/dxr-135.pfm
python tools/bitterli_benchmark.py --archive out/ref/bedroom.zip --output out/photo --dxr $dxr --size 640 --spp 128 --repeats 1
python tools/preview.py out/photo/dxr-0.pfm --output out/photo/preview.png --tone-map aces
```

最後の表示には opencolorio 2.6.0 を使用。どちらの実行ファイルも省略すると変換のみ。
SHA-256 が固定値と異なる ZIP は展開しない。配布 XML と LICENSE を保持し、生成した bedroom/bedroom.rt、線形 PFM、各描画の統計、benchmark.json を出力。
比較用 PFM は手動で同じカメラ・材質・深度・解像度を選ぶ。参照は別 seed とする。

## 変換条件

Mitsuba 3 版のカメラ行列、水平画角65度、16:9、2枚の矩形光源を使用。tent は box に変更。
元の70 OBJ配置のうち、半透明マスクを扱えないカーテン2配置を標準で除外する。
`--opaque-curtains` は70配置で不透明な拡散反射に置換する対照条件。窓の光を遮るため両者を混ぜない。
画像4枚は最大辺1024で sRGB を線形化。roughplastic は拡散、roughdielectric は平滑ガラス、
roughconductor は正面反射率色の GGX（α下限0.125）に近似。面法線指定はOBJ側の法線に従う。
配布画像との一致を意図しない。Mitsuba や Tungsten での原版との数値比較は未実施。

## 実測

Windows Release、i7-13700KF、RTX 4070 Ti、160×90、深度8、4 spp、seed 0〜2。
時間は3回の中央値。起動から終了までにOBJ読込、構築、出力を含め、事前のZIP取得と変換は含めない。
誤差は3枚の平均と同じ変換版の DXR 512 spp（seed 135）との差。線形Yの絶対差の平均と99パーセンタイルを全景と中央半幅・半高で評価。

|方式|起動から終了|描画区間|全景 MAE / P99|中央 MAE / P99|
|---|---:|---:|---:|---:|
|CPU|9.85 s|4099.64 ms|0.17867 / 1.78565|0.23693 / 2.27397|
|DXR|7.52 s|1.067 ms|0.17832 / 1.71160|0.23046 / 2.24195|

DXRの描画区間はGPUディスパッチのみ。CPUの描画区間と範囲が違う。
640×360、128 spp の DXR は1回で GPU 225.02 ms、AS構築87.58 ms、起動から終了6.89 s。
低解像度では描画以外の時間が支配的。参照にもノイズと共有の系統誤差が残る。等時間比較とVRAM計測は未実施。
