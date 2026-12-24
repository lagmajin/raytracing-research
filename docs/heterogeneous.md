# 不均質媒質の CPU・GPU パストレーシング

[固定方向の実験](grid-and-cv.md) を一般方向のレイへ拡張し、CPU の trace でカメラ、反射後の経路、媒質内散乱、影の透過率に使用する。DXR 版の条件と測定値は末尾を参照。

## 再現

Release ビルドと Python の mitsuba、numpy が必要。ルートで順に実行する。

~~~powershell
cmake --build build
ctest --test-dir build -C Release
python tools/hetero_refs.py
python tools/bench_hetero.py
python tools/check_hetero.py
python tools/hetero_view.py
~~~

最後のコマンドで out/hetero/comparison.html ができる。別の密度場は rt_render の --density-grid ファイル名で指定する。シーン内の medium の箱を各軸 32 等分し、境界を含む 33³ 個の非負有限な float32 を x 最速、次に y、z の順で並べる。測定環境はリトルエンディアン。--grid-flat で階層を無効化する。密度ファイルを指定しなければ従来の均質媒質を使う。

## 1　一般方向の格子走査

媒質の箱とレイの区間を交差させ、各軸で進行方向の次の面までの t の最小値を求める。平行な軸は候補から外す。面上のセル選択は同じ面の通過時刻を比較して補正し、固定の微小量で進めない。単位方向ベクトルを前提にセルごとの三線形密度を 2 点 Gauss 則で積分する。

別実装の全格子面列挙、時刻ソート、8 頂点重みと Simpson 則で比較した。ランダム方向、内部出発、軸平行、頂点通過、近接する面交差を含む 2005 区間で密度積分と透過率の絶対差が 1e−11 未満。1672 件で衝突までの積分値と目標との差が 1e−10 未満。倍精度の有限な試験範囲での結果。

## 2　階層的空領域省略

1 セルが参照する 8 頂点に正値があれば占有。上位は子 8 個の論理和で 32³ から 1³ まで 6 段、フラグ本体 37449 バイト。現在セルから上へ空の祖先を探し、最大の空ブロックの出口まで進める。非負の三線形補間ではその区間の積分はゼロ。

i7-13700KF、単一スレッド、64²、16 spp、深度 8、seed 510–516、順序をシャッフル。時間は BVH・階層構築と描画の合計の中央値。ファイル I/O は除外。セル数は影を含む積分区間数の平均。

|場面|全走査 → 階層 ms|評価セル数|高速だった回数|
|---|---:|---:|---:|
|局所的な雲|688.27 → 408.63|15774308 → 2724261|7/7|
|全域に密度がある霧|809.15 → 822.60|15874903 → 15874903|2/7|

雲は 40.6% 短縮。密な霧では省略がなく中央値で 1.7% 増えた。全 14 組で PFM の線形 RGB は完全一致した。[全試行](measurements/hetero.json)

## 3　散乱・影の統合と Mitsuba 比較

消散係数は σt(x)=(σa+σs)ρ(x)。区間積分を S とすると透過率は exp(−(σa+σs)S)。目標密度積分 −log(1−u)/(σa+σs) に達する最初のセルだけ 36 回二分し、衝突時に一定アルベド σs/(σa+σs) を掛ける。位相は既存の HG。影では逆変換せず区間全体を積分する。空間的に変わるアルベドと位相関数は未対応。

scenes/fog.rt の箱、σa=.08、σs=.65、g=.35。Mitsuba 3.9.1 scalar_rgb の volpath と heterogeneous / gridvolume を使用。格子の両端の標本中心を箱の面に合わせるためテクスチャ変換を片側半セルずつ広げた。深度 8、CPU は 256 spp、seed 1793。Mitsuba は各 1024 spp、seed 6123 と 7432。相対 RMSE は 2 枚平均に対する線形 RGB の RMSE を参照 RMS で割った値。補正 MSE は独立参照 A,B に対する (CPU−A)(CPU−B) の平均。

|場面|CPU 平均|参照平均|相対 RMSE|補正 MSE|
|---|---:|---:|---:|---:|
|雲|.38051|.38113|2.98%|.001663|
|密な霧|.32275|.32279|7.68%|.003273|

[測定値](measurements/hetero_quality.json)。平均が近くても局所誤差は残る。高 spp の CPU は 1 シードで、残差をすべて標本雑音とは判定できない。

## 4　DXR 1.1 インラインへの移植

HLSL cs_6_5 で三線形密度、任意方向のセル走査、6 段の占有階層、2 点 Gauss 積分、自由行程逆変換、HG 散乱、面・媒質の直接照明と影の透過率を実装。FP32、衝突区間の二分は 18 回。走査が進まない場合や 100 回で終わらない場合は GPU カウンターを検査して失敗扱いにする。CPU で構築した密度と占有フラグを GPU に転送する。占有フラグも float として格納し、追加は 149796 バイト。

RTX 4070 Ti、ドライバー 621.47。時間は 64²、16 spp、深度 8、seed 510–516、順序をシャッフルした 7 組の GPU dispatch 中央値。CPU の階層構築、転送、AS 構築、画像保存は除外。画質は別の 256 spp、seed 517 で CPU 試験と共通の Mitsuba 参照 2 枚と比較した。

|場面|全走査 → 階層 ms|高速だった回数|GPU 平均|参照平均|相対 RMSE|補正 MSE|
|---|---:|---:|---:|---:|---:|---:|
|雲|8.264 → 7.271|5/7|.38214|.38113|2.96%|.001640|
|密な霧|9.374 → 11.666|0/7|.32268|.32279|7.95%|.003534|

階層化で雲は中央値 12.0% 短縮、密な霧は 24.5% 増加。全 16 組で同一シードの全走査と階層の PFM は完全一致した。これは試験範囲の観測で、任意の FP32 入力での同一性保証ではない。GPU と CPU は乱数・精度・自由行程探索の反復数が違う。媒質の実験は通常のインライン経路で、CLAS、履歴再利用、影抽選との併用は未対応。

[測定値](measurements/gpu-medium.json)。参照生成後に以下を実行する。比較ビューは out/hetero/gpu-comparison.html。

~~~powershell
build/rt_dxr.exe scenes/fog.rt out/fog-gpu.pfm 256 517 8 --density-grid out/hetero/cloud.bin
python tools/bench_gpu_medium.py
python tools/hetero_view.py --gpu
~~~

CPU と DXR の --grid-auto は空ブロック率から全走査と階層省略を選択する。[選択条件と測定](spatial-sweep.md) を参照。

## #24 NanoVDB の小格子 CPU 比較

2026-12-24 UTC、[OpenVDB v14.0.0](https://github.com/AcademySoftwareFoundation/openvdb/tree/ecae2bda85744412b0cd47e1b8e1e4e76beb7b88/nanovdb)、Apache-2.0。Windows x64、Clang C++17 -O3、Core i7-13700KF。NanoVDBヘッダをローカル参照し本体に同梱しない。OpenVDB本体・CUDA・追加並列ライブラリは不使用。CPU単一スレッドで予熱2回後13回、走査順を交替。[実測値](measurements/volume/nano.json) の中央値。単位はバイトとms。

|33³|非ゼロ点|Nanoバッファ|木構築|変換|密配列走査|Nano走査|全点復元|
|---|---:|---:|---:|---:|---:|---:|---:|
|雲|2998|356544|0.070|0.560|0.0555|0.391|0.090|
|霧|35937|573088|0.233|0.929|0.0461|0.281|0.090|

密配列143748バイトに対して疎な雲でも2.48倍。木の一時領域、ピークRSSや既存階層の補助配列は含まない。各列の中心を通る1024本の軸平行レイで4隅平均と台形積分を使い、長さ2.2、消散係数0.73で透過率を計算。三線形場は区間内で軸方向に線形なので実数上は厳密。全点と全透過率が一致。空領域を飛ばさず同じ位置を照会する試験で、既存階層とNanoVDBの専用スキップ同士の比較は未実施。

Nanoから密配列へ復元後、fog.rt の既存CPUパストレーサーで64²、64 spp、深度8、seed 901〜903を描画。元の密配列とのPFM差ゼロ。Mitsuba volpath 1024 spp×2の平均に対するRGB MSEは雲0.005984、霧0.014149。画像は変換検査でありNano直接描画の時間ではない。小格子への採用は保留。動的更新、大格子、VRAM・転送・GPU走査は未検証。

~~~powershell
git clone --depth 1 --filter=blob:none --sparse --branch v14.0.0 https://github.com/AcademySoftwareFoundation/openvdb.git out/vdb14
git -C out/vdb14 sparse-checkout set nanovdb/nanovdb
clang++ -std=c++17 -O3 -Iout/vdb14/nanovdb tools/nanovdb_columns.cpp -o out/nanocol.exe
python tools/hetero_refs.py
python tools/bench_nanovdb_columns.py
~~~
