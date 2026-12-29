# 19〜27　DXRの常駐キューと小型推論

Windows、RTX 4070 Ti、621.47、Release。Junkshop native.rt、1920×1080、seed 42、深度4、適応上限12 spp、毛髪AABBとLUT。常駐後にPFMを1枚保存し、画像を転送しない7枚のGPUタイムスタンプ中央値を各プロセスで計測した。数値の組は順方向と逆方向の別プロセス、単位はms。[測定列](measurements/studio-backlog.json)の samples は全体、交差、材質、影の順。plain19は全体のみ。段階は直前の時刻から次までの同期等を含み、最終解決は全体にだけ入る。別系列間の絶対値は外部負荷や構成が異なるため比較しない。既定は変更しない。

## 19〜20　影キューと同期

- d19 通常415.86 / 412.47、既存の影Work Graphsを常駐に拡張すると282.76 / 289.62。影段245.96 / 246.22 → 126.17 / 128.81。追加のグラフ作業領域5,762,184 B。グラフ単体の起動費やハードウェア待ち理由は分離できていない。
- plain19 段階計測なしでも416.09 / 410.35 → 297.56 / 292.25。PFMのSHA-256一致。約29%短縮を再現。対象GPUで有望な選択肢。長時間の裾や別機種での再現は未確認。
- Enhanced Barriers単独404.50 / 419.14、グラフ併用289.79 / 291.17。単独の改善は再現せず。D3D12検証層の初回警告1328はDEFAULTバッファ初期状態の暗黙変更で、各10件。COMMONを明示後のvalidate21、validate26finalは警告・エラーとも0。検証層の時間は不採用。

## 21〜23　Waveの予約と材質共有

d21 通常407.56 / 417.59、既存Wave集約408.28 / 416.36、4列のWavePrefixCountBits 417.70 / 412.75、WaveMatchの材質先頭共有411.26 / 412.90、WaveMultiPrefixCountBitsで列別順位411.88 / 429.19。PFM一致。通常を両順序で上回らず保留。

別のcounts出力では論理予約74,093,168件に対して非空Wave 4,967,131件、材質参照44,702,933件に対してWave内先頭8,866,707件。実メモリトランザクション数ではない。DXILでprefixの4個のprefix命令、matchのWaveMatchと15個のlane読出し、multiのWaveMatchとmulti-prefixを確認。順位の変化はこの固定seedで画像に現れなかった。レーン分布を変えた一般保証はない。

## 24〜25　低精度と行列推論

- d24 毛髪LUTの正規化した中間演算だけをhalf化。角度・確率密度・累積は維持。DXILでhalf演算82箇所。415.28 / 409.43 → 413.54 / 408.63、線形RGB差RMSE 9.064e-6、最大0.01632、235,348画素に差。短縮は小さく保留。SASS、レジスタ退避、より高い輝度での範囲は未確認。
- caps25 通常SM6.9でtier 0。別プロセスで[Agility](https://devblogs.microsoft.com/directx/directx12agility/) 1.722.1-previewと実験的SM6.10を有効化しtier 16。照会した4組のうちhalf入出力のみflags 9。DXC 1.10.2611の行列版はPSO作成時0x8007000e、原因未確定。両方をpreview 1.10.2605.37で再コンパイルした。
- model25 既存の8→12→3のフィルタ重み推論と[行列積](https://microsoft.github.io/hlsl-specs/proposals/0035-linalg-matrix/)版8→16→4の比較。Junkshopの固定PFMから5×5近傍で作った入力を常駐。CPUでの重み変換とファイル書込は初回約1.00 ms。4回ウォームアップ後ABBA順32回×5プロセス。入力変換、FP32 softmax、UAVバリア込み、転送・特徴生成は除外。各プロセスの中央値の中央値はFP32 0.230912、half 0.231936。出力重みRMSE 0.000290、最大0.003724。高速化せず。ニューラル放射輝度キャッシュや最終画像の評価には外挿しない。

## 26　GPU Upload Heaps

d26 ジオメトリ345,605,724 Bを直接GPU_UPLOADに書く。割当・マップ・書込み60.59 / 60.20 → 65.19 / 63.01。初回GPUコピー22.68 / 21.69 → 0。別のステージング領域が不要になるが、プロセス起動からreadyまで4945 / 4850 → 5069 / 5399。常駐410.76 / 425.13 → 410.13 / 417.49、PFM一致。実VRAMピークと動的再転送は未検証。計測後に初期状態をCOMMONへ修正し検証層で再確認した。起動短縮の根拠はない。

## 27　ExecuteIndirect

グローバルキューではローカル専用の間接光フィルタを使わない。ウォームアップ時だけキュー見出しを回収。countは最大1コマンド、zeroは件数バッファなしで起動幅0を許す。ともに16 Bの引数コピーと4回の遷移込み。fullは引数を転送せず全画面起動して有効範囲をシェーダーで検査。

|条件|空キュー|count|zero|full|
|---|---:|---:|---:|---:|
|d27 Junkshop、延べ113,614,584要素|0/132|489.14 / 521.45|537.31 / 631.44|743.15 / 818.62|
|empty27 視野外の毛髪・三角形|132/132|5.96 / 5.92|4.56 / 4.72|7.98 / 7.87|

各行内でPFM一致。validate27は全空条件で警告・エラー0。実シーンで全画面起動より有利だが、空の省略が原因ではない。全空では件数制御が逆効果で、中間の空率や他シーンでの分岐点は未測定。既存countを維持。

## 再実行

リポジトリ直下のPowerShellで実行。通常のDXRビルドとJunkshop変換は[junkshop-studio](junkshop-studio.md)参照。empty27はtests/studio_service.pyのstrand.rtを1920×1080、camera 2 0 2 4 0 4 0 1 0 45にしてnative変換。検証は --validate --count 1 を別実行する。

~~~powershell
cmake --build build-hybrid-preview-dxr --config Release --target rt_studio_lanes rt_dxr --parallel 2
$p='experiments/renderer-performance'
$s='out/interiors/studio/native.rt'
python $p/studio_gpu_trials.py $s --plain --modes base graph graph base
python $p/studio_gpu_trials.py $s --modes base wave prefix match multi multi match prefix wave base
python $p/studio_gpu_trials.py $s --modes base half half base
python $p/studio_gpu_trials.py $s --modes base upload upload base
python $p/studio_gpu_trials.py $s --queue global --modes count zero full full zero count
# preview NuGetを$d、preview DXCを$d/previewに展開。開発者モードが必要。
$d='out/coop25'
clang++ -O2 -std=c++17 -I$d/build/native/include $p/linear_caps.cpp -o $d/linear_caps.exe -ld3d12 -ldxgi
clang++ -O2 -std=c++17 -I$d/build/native/include $p/linear_model.cpp -o $d/model.exe -ld3d12 -ldxgi
& "$d/linear_caps.exe"
& "$d/linear_caps.exe" --preview
foreach($mode in 0,1) {
    & "$d/preview/bin/x64/dxc.exe" -I "$d/preview/inc/hlsl" -T cs_6_10 -enable-16bit-types -HV 2021 -O3 -D "COOP=$mode" -Fo "$d/model$mode.dxil" "$p/linear_model.hlsl"
    if(!$?) {throw "DXC failed"}
}
python $p/linear_model.py out/fiber17/base-dxr.pfm $d
~~~
