# 同じ白の照明で反射色が変わるか

[Issue #32](https://github.com/lagmajin/raytracing-research/issues/32)・[参照研究の採否](source-review-2026-12-26.md)・[少数点への削減と波長抽選](spectral-sampling.md)

**結論**　同じ白色点、同じ相対照度でも、照らされた物の色は変わった。測定スペクトルを混ぜた例では、青緑の板に直接光だけで ΔE00 = 14.63 が生じた。灰色の板にも、色のある壁から光が回り込むと差が出た。逆に幾何、可視性、散乱方向の抽選は共通なので、2条件をまとめて計算できる。64×64 の実験で DXR の描画時間は2枚分 13.29 ms から 6.76 ms になった。

## まず試す

[ビルド手順](../README.md#ビルド)の実行ファイルと Python 環境を使う。データは初回のみ取得し、SHA-256 を確認する。場面や解像度ごとに出力ディレクトリを分ける。

```powershell
python tools/spectral_scene.py --out out/led --family brendel --size 96 --objects
build/rt_render.exe out/led/room.rt out/led/cpu.pfm 256 211 6 --workers 6 --spectral-pair out/led/broad-full.txt out/led/narrow-full.txt
build/rt_dxr.exe out/led/room.rt out/led/gpu.pfm 8192 211 6 --spectral-pair out/led/broad-full.txt out/led/narrow-full.txt
python tools/spectral_preview.py --out out/preview --size 512 --frames 32 --spp 1024
```

- `--spectral-table file` なら1条件。`--spectral-pair A B` なら同じ経路で2条件を計算する。上の GPU 例では `gpu.pfm` と `gpu.pfm.second.pfm` が**線形 XYZ**、`gpu.pfm.json` に色空間、波長数、状態数、遷移数、表の構築時間を記録。指定なしは従来どおり線形 RGB。
- `out/preview/spheres.png` は左から A、B、各画素の ΔE00。A と B は表示時だけ sRGB に変換して範囲外をクリップする。右の色差はクリップ前の XYZ から計算し、16 以上は同じ表示色になる。レンダリング中の空間フィルタは使わない。
- 512×512、1,024 spp × 32 seed の実機描画で、奇数・偶数フレームの平均画像の半差を使った相対ノイズ推定は A 0.0735%、B 0.0732%、線形の A−B 0.420%。これは信頼区間や ΔE00 の誤差ではない。

## 何をそろえたか

開口のある拡散室に、上向きの床、側壁、天井の面光源、奥の壁に3枚の色票を置く。照明の位置、形、出射方向分布と光源の XYZ を共通にする。光源の相対 Y = 1、xy = (0.31272660, 0.32902315)、放射輝度倍率 9。等しいのは同じ位置・姿勢での直接照明の相対照度である。色のある物体を経た間接光は変化しうる。絶対値の lux 校正や視覚順応は扱わない。

|照明|波長|A|B|
|---|---|---|---|
|合成|380–780 nm、401点|ガウス中心 450/535/610 nm、σ 14/44/44 nm|457/542/609 nm、σ 8/10/8 nm|
|測定値から合成|400–700 nm、301点|Brendel の CSV 第 9/11/21 行|第 4/14/22 行|

両方とも、3本のスペクトルの線形結合が目的の XYZ になるよう連立方程式を解き、全係数の非負性を確認した。A を `broad`、B を `narrow` と呼ぶ。後者の組は市販 LED の測定値を 2 nm から 1 nm へ線形補間して混ぜた仮想照明。市販品2台の性能比較には使えない。側壁は TU Berlin の S2 と WC1、灰は反射率 0.5、深赤と青緑は [生成式](../tools/spectral_scene.py)による合成。RGB 材質は照明 A の1回反射の XYZ に合わせて決め、B でも同一値を使う。RGB 光源は A と B で同色なので、RGB の結果も両条件で共通になる。

## 光源の変更と色移り

Mitsuba 3.9.1、`cuda_ad_spectral`、64×64、各 524,288 spp、512 spp ごとに seed を替えて倍精度で集計した。深さ2は直接照明、深さ6は最大5反射。CIE 1931 2° の X、Y、Z 等色関数を [specfilm の感度](https://mitsuba.readthedocs.io/en/stable/src/generated/plugins_films.html#spectral-film-specfilm)に指定。共通の基準白 (0.95047, 1, 1.08883) を使い、色票中央の平均 XYZ を Lab に変換してから ΔE00 を計算した。各画素の色差を平均した値とは異なる。

|参照画像の A 対 B|深赤|灰|青緑|
|---|---:|---:|---:|
|合成、直接|2.494|0.011|6.217|
|合成、最大5反射|2.803|0.270|6.181|
|測定値の混合、直接|10.068|0.014|14.633|
|測定値の混合、最大5反射|11.219|1.763|15.627|

直接照明の灰は離散計算の理論値が 0。Mitsuba は同じ波長点の値を線形補間して連続波長を抽選する。こちらの台形則とは積の積分が異なり、独立に生成した参照画像には標本誤差も残る。参照を2群に分けた半差から推定した画像全体の相対ノイズは 0.043–0.117%。[CIEDE2000 の照合データ](https://www.hajim.rochester.edu/ece/sites/gsharma/ciede2000/)の34組で実装の最大絶対差は約 0.00005。係数はすべて1。

灰色票への回り込みを分けるため、A での Y を維持して反射率を波長一定に置換した。DXR、8,192 spp × 3 seed、深さ6。照明間は共通乱数を使用。

|灰色票の ΔE00|元の部屋|側壁だけ無彩色|他の色票だけ無彩色|両方とも無彩色|
|---|---:|---:|---:|---:|
|合成|0.296|0.081|0.245|0|
|測定値の混合|1.779|0.124|1.760|0|

この配置では側壁を無彩色にすると差が大きく減った。各対照には複数回反射が含まれ、色差は非線形なので、差し引きで反射経路ごとの寄与率を求めることはできない。

## 実装と制約

入力は空白区切り。`#` 以降はコメント。先頭行にシーンの材質名を指定する。各行は厳密に増加する正の nm、光源 SPD × 等色関数 × 積分重みの非負 XYZ、各材質の [0,1] の反射・透過の倍率。積分重みには端点の半幅も含める。以下は動作確認用の仮想的な3点の例。

```text
nm X Y Z red teal
420 0 0 1 0.10 0.80
555 0 1 0 0.25 0.90
640 1 0 0 0.80 0.10
```

各光源は同じ SPD を使い、シーン側で白色の強度を掛ける。表にない材質は無彩色に限る。2表は材質名と順序をそろえる。波長点は別々でもよい。全く同じ反射率の列は、散乱方向の規則が異なっても計数を共有できる。2表のときは両方で一致が必要。

波長 j の重みを Wⱼ、材質 k の倍率を ρₖⱼ、通過回数を cₖ とすると、色に依存する部分は

```text
J(c) = Σⱼ Wⱼ Πₖ ρₖⱼ ^ cₖ
```

となる。[前計算](../src/spectral.cpp)で各状態を一つの親から作る。反射の順序は幾何には必要でも、この積の計算には不要。1条件では光源色に J(0) を含め、状態 c から c′ に進むたびに XYZ ごとの J(c′)/J(c) を掛ける。分母が 0 なら非負性により子も 0。2条件では幾何側を無彩色に保ち、光源ヒットと直接照明の寄与に、それぞれの絶対値 J を掛ける。片方のスペクトルのゼロで他方の寄与を消さない。

- 色の異なる列が K 本、最大の着色回数 d のとき状態は C(K+d,d)、遷移は d≥1 で K C(K+d−1,d−1)。球のある例では同じ倍率を共有して K が7から4へ減り、d=5 で状態 792→126、遷移 2,310→280。DXR の表本体は1条件 280×16 = 4,480 B、2条件 (280+1)×32 = 8,992 B。アロケーションのパディングや画像は別。
- 表は1～8材質、最大4,096波長、深さ1～64、最大524,288状態、最大1,048,576遷移、状態数×2表の波長数合計が 268,435,456 以下。直積が大きくなる場面には向かない。
- 拡散面、波長によらない GGX、鏡、屈折率一定のガラスを対象にした。ガラスは界面を通るたびに同じ分光倍率を反射・屈折に掛ける。距離依存の吸収、分散、蛍光、角度で分光形状が変わる一般の BRDF は対象外。テクスチャ、環境光、媒質、unlit は受け付けない。DXR は通常のインラインシェーダーを使う。
- 2条件では経路ごとの終了判断を分けないため、固定サンプル数とし、ロシアンルーレット、局所省略予算などとの併用を制限。白色点と相対 Y をそろえる処理は実験用の生成器が担当し、一般の表の入力時には自動補正しない。
- CPU は倍精度、DXR も表の前計算は CPU の倍精度、アップロード後は単精度。積の小さいチャネルのアンダーフロー、状態遷移の丸め、極端な高輝度での累積誤差は実数式の同値性から保証できない。

## 誤差をそろえた時間比較

Windows、Release、Ninja、Clang 22.1.3、C++17、DXC `cs_6_5 -O3`。Core i7-13700KF の6スレッド、GeForce RTX 4070 Ti、ドライバ 621.47、D3D12 DXR。すべてこの機器での実測。CPU 描画はレンダラーの `render_ms`、DXR はタイムスタンプによる `gpu_dispatch_ms`。プロセス時間は起動、シーンと分光表読込、DXR 初期化と読戻し、PFM と JSON の出力、終了を含む。Python の表生成費と参照作成費は別。

誤差は色票3枚の内部を結合し、線形 XYZ の `||画像−参照||₂ / ||参照||₂` を seed ごとに求め、二乗平均平方根で集約した。時間は中央値。合成照明 B、64×64、深さ6、32/128/512/2,048 spp、4 seed。候補順をシャッフル。Mitsuba の参照に対し2%以下となった最初の測定点を比べた。

|方式|spp|相対 RMSE|プロセス ms|うち CPU 描画または GPU dispatch ms|うち表作成 ms|
|---|---:|---:|---:|---:|---:|
|CPU 401点|512|1.707%|848.2|828.3|2.61|
|CPU 15点、1回反射を保存|512|1.707%|847.7|832.3|0.27|
|DXR 401点|512|1.694%|574.9|7.39|2.53|
|DXR 15点、1回反射を保存|512|1.694%|572.1|7.29|0.20|

2,048 spp でも RGB は CPU 3.69%・DXR 3.69%、白を補正したほぼ等間隔15点は 8.01%・7.99% で未達。401点では 0.89%・0.83%。測定した spp の間での境界は未検証。少数点化で表作成は軽くなる一方、経路ごとの参照回数は変わらない。プロセス時間の小さな差から描画の高速化を主張しない。点の選定費用は[別実験](spectral-sampling.md)を参照。

## 2条件で経路を共有したときの費用

合成照明 A と B、各401点。深さ6、5 seed、各 seed で A 単体・B 単体・2条件一括の順をシャッフル。常駐時は各条件の時間の中央値を求めてから seed 間で比較した。プロセスの測定は常駐なしの別試行。

|機器、spp|区間|別々の合計 ms|一括 ms|seed ごとの比の中央値|
|---|---|---:|---:|---:|
|CPU、128|常駐3回の描画|419.445|209.311|0.501|
|DXR、512|常駐9回の dispatch|13.292|6.756|0.509|
|CPU、128|プロセス|444.269|224.863|0.506|
|DXR、512|プロセス|1,130.489|584.193|0.517|

DXR 常駐の対ごとの比は 0.501～0.557。別々に出した PFM との最大成分絶対差は CPU 0、DXR 4.77×10⁻⁷。2枚目の書き出しと色の累積は残る。GPU のプロセス時間には一度で済む初期化の削減も含む。

### 光沢・ガラス・鏡を追加した検算

測定値の混合、96×96、深さ6。GGX は粗さ 0.26、ガラスは IOR 1.5。参照 262,144 spp、CPU 256 spp × 2 seed、DXR 8,192 spp × 3 seed。画像は seed 間で平均してから比較した。球の中心から画素中心を通る視線までの距離を半径で割った値が 0.85 未満を内部、0.9～1.1 を輪郭付近とした。球同士や前景による遮蔽のないこの配置に限る。

|照明 B の相対 RMSE|全体|光沢 内／輪郭|ガラス 内／輪郭|鏡 内／輪郭|
|---|---:|---:|---:|---:|
|CPU|1.272%|2.375 / 2.736%|10.244 / 4.324%|2.973 / 3.484%|
|DXR|0.231%|0.493 / 0.496%|1.304 / 0.624%|0.347 / 0.573%|

A での全体は CPU 1.253%、DXR 0.188%。暗いガラス内部の相対誤差が大きい。B のガラス内部の平均 XYZ から求めた ΔE00 は CPU 0.060、DXR 0.014。参照自身の半差の推定は全体で A 0.082%、B 0.152%。CPU と DXR の spp が異なるため、この表から機器間の精度差は決められない。2枚分の CPU 描画は 2,112.22→1,037.49 ms、DXR は 446.38→224.83 ms。別描画との最大絶対差は上の拡散室と同じ範囲だった。

## 再現手順

```powershell
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DRT_TEST_DXR=ON
cmake --build build
ctest --test-dir build --output-on-failure
python -m unittest discover -s tests -p "test*.py"

python tools/spectral_scene.py --out out/spectral
python tools/spectral_scene.py --out out/brendel --family brendel
foreach ($folder in 'out/spectral','out/brendel') {
    python tools/spectral_reference.py --out $folder --spp 524288 --batch 512
    python tools/spectral_benchmark.py --out $folder --run high --backend dxr --lamp broad narrow --rules rgb full fit1 grid1 fit2 grid2 --spp 16384 --seeds 401 691
    python tools/spectral_report.py --out $folder
    python tools/spectral_controls.py --out $folder
}
python tools/spectral_benchmark.py --out out/spectral
python tools/spectral_benchmark.py --out out/brendel --run cross --backend cpu dxr --spp 256 --lamp broad narrow --rules full rgb fit1 --seeds 607 809 1009
foreach ($n in 0,3) { python tools/spectral_pair_bench.py --backend cpu --spp 128 --resident $n }
foreach ($n in 0,9) { python tools/spectral_pair_bench.py --backend dxr --spp 512 --resident $n }

python tools/spectral_scene.py --out out/objects --size 96 --family brendel --objects
python tools/spectral_reference.py --out out/objects --depth 6 --spp 262144 --batch 256
python tools/spectral_pair_bench.py --out out/objects --backend cpu --spp 256 --seeds 211 431
python tools/spectral_pair_bench.py --out out/objects --backend dxr --spp 8192 --seeds 211 431 739
python tools/spectral_report.py --out out/objects --objects
```

`RT_TEST_DXR` は対応する実機があるときだけ有効化する。テスト用の3波長入力はネットワーク不要。`spectral_math` は NumPy を使う。各実験の `inputs.json`、`high/comparison.png`、`high/comparison.json`、`sweep/summary.json`、`pair-*/results.json`、`object-errors.json` に条件と結果を保存する。測定後に条件を変えた場合は、混在を避けるため別ディレクトリで再生成する。

## 反射を途中で打ち切る影響

`--spectral-table` に `--spectral-depths 2,6,10,15` を加えると、指定した最大深度の画像に加えて `.d2.pfm` 等を保存する。`--spectral-tails 15,21,25,37` なら各深さより後の寄与を直接積算した `.tail15.pfm` 等になる。指定は昇順の1～4個。光源に当たったときはその頂点、面から光源を抽選したときは光源を含む次の頂点まで数える。深度で抽選や重みが変わらないよう、終端 NEE、prefix、ロシアンルーレット等との併用を制限。指定なしのカメラはこのモードで `--camera-iid` と同様に各標本で初期化する。照明によって反射率が完全にゼロになる場合も、別描画の比較には `--camera-iid` をそろえると次の標本に乱数消費の差が及ばない。

```powershell
python tools/spectral_reference.py --out out/objects --depth 2 10 15 21 25 37 49 --spp 262144 --batch 256
python tools/spectral_depth.py --backend cpu --spp 64
python tools/spectral_depth.py --backend dxr --spp 512 --resident 5
python tools/spectral_depth.py --backend dxr --spp 512
python tools/spectral_depth.py --backend dxr --spp 8192 --shared-only --seeds 3701 3779 3821 3911 4007 4211 4253 4357
python tools/spectral_report.py --out out/objects --run depths-dxr-narrow-2-6-10-15-21-8192-r0-shared --depths
python tools/spectral_depth.py --backend dxr --spp 4096 --depths 15 21 25 37 49 --shared-only --tails --seeds 3701 3779 3821 3911 4007 4211 4253 4357
```

球のある96²の B、深度2・6・10・15・21 の5枚、5 seed で個別出力と成分差0。CPU 64 spp の描画は 1,464.31→395.40 ms、DXR 512 spp の常駐5回の dispatch は 117.27→40.91 ms。常駐なしのプロセスは CPU 1,555.04→423.18 ms、DXR 2,081.00→430.25 ms。追加画像の GPU 出力は4枚×16 B×96² = 576 KiB で、読戻し先も同量必要。4材質で20回反射までの 35,420 遷移は、[ソート済み訪問列の先行する兄弟を参照](../include/spectral_layout.hpp)して辞書検索なしで作る。全遷移を独立した回数ベクトルの辞書と照合するテストを含む。

8,192 spp × 8 seed の DXR で深さ21よりも深さ10は総 Y が 0.0641% 小さく、鏡の輪郭の ΔE00 の95百分位は1.288。深さ15では 0.0028% と0.144。深さ21の全画像の Mitsuba に対する相対 RMSE は 0.188%。深さ49（48反射）では 4,096 spp × 8 seed で 0.198%。深度37より後の Y は全体の 1.275×10⁻⁹。後半が正だった画素と seed の組 70,876 件中 69,064 件で、単精度 PFM の累積画像同士を引くと 0 になった。これらは後半の Y 合計の39.4%を占めた。後半を直接加算した値にも丸めと標本誤差が残る。48反射を超す寄与は未検証。

## データの出典

[読み込みとハッシュ検査](../tools/spectral_data.py)のみを同梱。取得データは `out` 以下に置く。補間・切り出し・重み付けを施した入力表を配布する場合も各出典とライセンスを確認する。

- [CIE 1931 2° 等色関数](https://doi.org/10.25039/CIE.DS.xvudnb9b)、CIE、CC BY-SA 4.0。元の CSV の[取得元](https://github.com/lagmajin/led-research/tree/6fff79136ce0c289140720107c0fed80fbcdac72/experiments/simulation/57-cie-multibounce)を固定。
- [TU Berlin 反射率データ](https://doi.org/10.14279/depositonce-11893.2)、Rudawski、Aydınlı、Broszio、2021、CC BY 4.0。S2、WC1、検証用 WC9 を[固定版](https://github.com/lagmajin/led-research/tree/6fff79136ce0c289140720107c0fed80fbcdac72/experiments/simulation/58-measured-surfaces)から取得。
- [市販 LED の分光測定値](https://haraldbrendel.com/ledspd.html)、Harald Brendel、CC BY-SA 4.0。元の29本のうちピークが 400 nm 以上の27本を対象にした。
