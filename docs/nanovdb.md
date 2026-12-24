# NanoVDB と既存密度格子の CPU 比較（#24）

## 条件

[OpenVDB v14.0.0](https://github.com/AcademySoftwareFoundation/openvdb/releases/tag/v14.0.0)
の `ecae2bda85744412b0cd47e1b8e1e4e76beb7b88` を使用。試した NanoVDB ヘッダーの SPDX は Apache-2.0。
[公式 FAQ](https://academysoftwarefoundation.github.io/openvdb/NanoVDB_FAQ.html) の説明では、生成済みの NanoVDB 格子は固定トポロジーを前提とする。
構造が変わる場合は別の格子の構築が必要になる。この試験では値の更新や GPU への転送は測っていない。

既存の[不均質媒質](heterogeneous.md)と同じ 33³ の FP32 節点値を使用。
雲は局所的な二つの密度塊、霧は全域が正値の場。座標と補間は同じで、ゼロを背景値として NanoVDB を構築した。
Core i5-13600KF、Windows x64、MSVC 19.51.36246 /O2、単一スレッド。
各10 seed、点40万個、密度アクセス17回。順序は交互に入れ替え、seed 内の中央値を集計。
構築は各 seed で5回。入力読み込みを除き、ビルダーへの挿入と NanoVDB への変換を含む。
[全標本](measurements/nanovdb-v14-cpu.json)。

|場|非ゼロ節点|dense＋階層 B|NanoVDB B|構築 ms|dense 点 ms|NanoVDB 点 ms|dense/NanoVDB 対応比|
|---|---:|---:|---:|---:|---:|---:|---:|
|雲|2,998|181,197|356,544|0.712|2.945|13.125|0.226|
|霧|35,937|181,197|573,088|1.472|2.948|11.213|0.261|

dense の143,748 B と既存階層の37,449 Bを合算。NanoVDB は GridHandle の常駐バッファのみ。
構築時の一時ツリー、入力配列、プロセス全体のピークメモリは含まない。
この実装の NanoVDB 常駐量は合計の1.97倍／3.16倍で、点アクセスは10 seedすべてで dense が速かった。
時間比は各 seed の dense/NanoVDB を先に求めた中央値なので、列の中央値同士の商とは異なる。

## 区間積分の対照

単位立方体の内部を結ぶランダムな3,000区間／seed を各格子面で分割し、各セルの2点 Gauss 則を使う。
区間と評価点の作成は時間外。両方式に同じ点と重みを渡し、密度積分と `exp(-0.7 S)` を計算する。
各方式7回の中央値を seed ごとに集約した。走査、空ブロック省略、光路生成の時間は含まない。

|場|dense ms|NanoVDB ms|対応比 dense/NanoVDB|最大透過率差|
|---|---:|---:|---:|---:|
|雲|1.509|3.481|0.421|1.28×10⁻⁸|
|霧|1.455|3.128|0.460|7.42×10⁻⁹|

点の最大絶対差は雲で7.14×10⁻⁷、霧で1.76×10⁻⁷以下。入力節点は両方とも FP32。
独自補間は FP64 で x→y→z、NanoVDB の float サンプラーは異なる順序と精度で補間するため、丸め位置も異なる。
この差は画像誤差の保証ではない。現行の dense 積分はセル内の値を再利用し、空ブロックも省略できるため、
この対照をレンダラー全体の速度比に外挿しない。33³では CPU の置換を保留する。大きな疎な場、動的更新、
GPU 常駐・転送費は別途検証が必要。

## 65³・129³への拡張

同じ連続密度場を細かく標本化した。既存レンダラーの格子は33³固定なので、ここでは汎用の密な節点配列との比較。
5 seed、点40万個、区間3,000本。時間比は対応 seed 比の中央値。
[全標本](measurements/nanovdb-v14-scale.json)。

|節点|場|dense B|NanoVDB B|構築 ms|点 dense/NanoVDB|積分 dense/NanoVDB|最大透過率差|
|---:|---|---:|---:|---:|---:|---:|---:|
|65³|雲|1,098,500|534,496|1.813|0.296|0.450|8.04×10⁻⁹|
|65³|霧|1,098,500|1,868,064|3.564|0.312|0.501|6.02×10⁻⁹|
|129³|雲|8,586,756|1,589,344|4.519|0.519|0.651|6.90×10⁻⁹|
|129³|霧|8,586,756|11,075,552|24.005|0.373|0.674|5.15×10⁻⁹|

129³の雲では NanoVDB が dense 配列より約81.5%少ない常駐バッファで済んだ。
一方、密な霧は129³でも約29%増え、点と積分の CPU 時間も全条件で dense より長かった。
メモリ制約の強い大きな疎場の候補として残す。GPUでの速度・転送・更新を測るまで採用判断は保留。

## 再現

Windows の Visual Studio x64 開発者プロンプトから実行する。

```powershell
./tools/get_nanovdb.ps1
cl /nologo /O2 /std:c++17 /EHsc /wd4819 /Iout/openvdb-v14/nanovdb tools/nanovdb_probe.cpp /Fo:out/nanovdb_probe.obj /Fe:out/nanovdb_probe.exe
./.venv/Scripts/python.exe tools/bench_nanovdb.py
./.venv/Scripts/python.exe tools/bench_nanovdb_scale.py
```
