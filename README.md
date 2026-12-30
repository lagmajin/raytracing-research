# Raytracing Research

[Ray Studio desktop app and CLI](apps/ray_studio/README.md) | [GPU output benchmarks](docs/studio-direct.md) | [Render profiles and comparisons](docs/studio-profiles.md) | [Research inventory](docs/studio-inventory.md)

[![CPU smoke](https://github.com/lagmajin/raytracing-research/actions/workflows/cpu.yml/badge.svg)](https://github.com/lagmajin/raytracing-research/actions/workflows/cpu.yml)
[![Code license MIT-0](https://img.shields.io/badge/code-MIT--0-16775b)](LICENSE)
[![C++17](https://img.shields.io/badge/C%2B%2B-17-295182)](CMakeLists.txt)

**Which rays can we skip, and how much image error does that introduce?**

A C++ renderer for testing light transport algorithms on CPU, DirectX Raytracing and Vulkan. Each experiment starts with a baseline and records the conditions under which a shortcut stops helping.

[**Compare three engines**](docs/parity.md) · [Gallery & credits](docs/gallery/README.md) · [Quick start](#quick-start) · [Contribute](CONTRIBUTING.md) · [日本語](#研究テーマとシーン別の検証)

[![The Junk Shop, Vulkan render](docs/gallery/junkshop.jpg)](docs/gallery/README.md)

| [Classroom · Vulkan](docs/gallery/classroom.jpg) | [Country Kitchen · DXR](docs/gallery/kitchen.jpg) |
|:--:|:--:|
| ![Classroom](docs/gallery/classroom.jpg) | ![Country Kitchen](docs/gallery/kitchen.jpg) |

*The Junk Shop* by Alex Treviño after Anaïs Maamar, *Classroom* by Christophe Seux, *Country Kitchen* by Jay-Artist. [Artwork licenses and changes](docs/gallery/README.md). Only the original software and documentation text use [MIT-0](LICENSE).

## Full HD · materials and lighting

Each cell shows **median seconds from launch to exit / linear RGB RMSE** on an RTX 4070 Ti. Click a scene for four full-resolution frames. A star marks the native engine that reads the original scene and supplies the separate 128 spp reference.

| Scene | This renderer | Cycles | Mitsuba |
|---|---:|---:|---:|
| [Junkshop](docs/gallery/junkshop-authored.jpg) | Vulkan 4.102 / 0.108 | 4.958 / 0.050 ★ | 1.508 / 0.234 |
| [Classroom](docs/gallery/classroom-authored.jpg) | Vulkan 2.924 / 0.229 | 2.019 / 0.101 ★ | 1.086 / 1.048 |
| [Kitchen](docs/gallery/kitchen-authored.jpg) | DXR 1.718 / 0.778 | 2.480 / 0.726 | 0.877 / 0.226 ★ |

Three fresh processes per path, 1920 × 1080, 16 spp or the closest renderer preset. Times include loading and output. Materials, light models and sample budgets differ. The native path has the lowest error in every scene. The Classroom conversion to Mitsuba has severe bright outliers. [Scene conversions and limitations](docs/authored.md) · [Raw measurements](docs/startup-results.json)

The optional `RT_FAST_LOAD=1` preset reduced median launch-to-exit time by **22.9% on Junkshop, 52.8% on Classroom and 28.5% on Kitchen** against the same executable with the preset off. Every full-resolution PFM matched byte for byte within each scene. [Stage timings and reproduction](docs/startup.md)

## What the experiments show

- **Matching path depth.** On Kitchen, the wrong bounce setting raised mean brightness by 56%. With direct lighting matched, all three engines agreed to within 0.00001 in mean linear RGB. [DXR, Cycles and Mitsuba measurements](docs/parity.md)
- **Texture memory.** In a level-zero-only DXR path, dropping unused mip levels reduced array storage by 25% with byte-identical output in the tested case. [Junkshop study](docs/junkshop-studio.md)
- **Scene preparation.** Junkshop took about 15 seconds from process launch to exit in the text-based DXR test, including about 13 milliseconds of GPU dispatch. The interval includes parsing, setup and output. [Raw measurements](docs/parity-results.json)

## Quick start

[CPU smoke](https://github.com/lagmajin/raytracing-research/actions/workflows/cpu.yml) runs manually only. Pushes and pull requests do not start it.

Windows, CMake 3.20+ and a C++17 compiler. This smoke render needs neither a GPU SDK nor downloaded scenes.

```powershell
cmake -S . -B build -DRT_ENABLE_DXR=OFF -DBUILD_TESTING=ON
cmake --build build --config Release --target rt_render rt_room_connection_tests rt_linking_visibility_tests --parallel 4
ctest --test-dir build -C Release -R '^(room_connections|linking_visibility)$' --no-tests=error --output-on-failure
./build/Release/rt_render.exe scenes/cornell.rt build/cornell.pfm 1 42 3
```

Open the linear RGB PFM in an HDR image viewer. For GPU work, use a separate build directory and the [cross-engine instructions](docs/parity.md#reproduce).

## Resident rendering

This separate experiment keeps the scene on the GPU and uses the Studio shaders. [Reproduce it](docs/studio-baseline.md) · [Raw timings](docs/studio-baseline.json)

### Junkshop · 1920 × 1080 · 12 spp cap

| RTX 4070 Ti · resident GPU time | Median | P95 | Requests |
|:--|--:|--:|--:|
| DirectX Raytracing | 374.19 ms | 381.20 ms | 20 |
| Vulkan | 270.76 ms | 278.28 ms | 20 |

One local GPU, two independent starts per backend. Excludes initialization, image transfer and external denoising. The backends produce different images. These timings do not establish equal-quality performance.

### 研究テーマとシーン別の検証

[DXR / Vulkan のレイ・材質・テクスチャ LOD と GPU 自動選択](docs/ray-lod.md)

[室内ベンチマーク　Contemporary Bathroom・Country Kitchen](docs/interior-bvh.md)

[旧ベンチマーク　Bedroom](docs/bitterli-bedroom.md) / [The Grey & White Room](docs/aesthetic/grey-room.md)

[Vulkan の面光源・材質・画質設定と実測](docs/vulkan-preview-quality.md)

Mitsuba 3 を参照に、光輸送の計算を省く条件と誤差を調べる研究用リポジトリ。
C++ の CPU パストレーサー、Windows DXR 1.1 の HLSL 版、比較用の実験を含む。
実装範囲と未実装の研究は [研究計画](docs/research.md) を参照。

[動的鏡面の履歴再利用・空間フィルタと照明段差](docs/mirror-clamp.md)・[NRD比較の接続条件](docs/nrd.md)・[境界への適応スーパーサンプリング](docs/mirror-pilot.md)・[パケット基底の誤差と容量](docs/mirror-packet.md)

[ロシアンルーレットのガイドと反対称ペア実験](docs/guided-roulette.md)

[CPU の BVH 走査と DXR の三角形入力の削減](docs/core-bvh.md)・[所有リポジトリの研究と採否](docs/source-review-2026-12-26.md)・[CPU/DXRでの分光輸送と2照明の経路共有](docs/spectral-transport.md)・[波長の削減と層化](docs/spectral-sampling.md)

[性能候補の比較と見送り](docs/renderer-performance-2026-12-26.md)・[環境マップの重点サンプリング](docs/environment-importance.md)

[動く形状の BVH 更新と経路再利用](docs/motion-refit.md)

[CPU/DXR の部分領域レンダー](docs/render-region.md)

[AOV の multi-channel EXR 出力と uint32 ID 保存](docs/export-exr.md)・[商用レンダラー機能の差分調査](docs/commercial-feature-gaps.md)

[確率的テクスチャ選択で色と法線の抽選を共有](docs/game/stochastic-normal-render.md#色と法線の相関付き確率サンプル)

[NRI の API 初期化とレイトレ capability probe](docs/nri-probe.md)

[DXR 1.2/2.0 tier probe と Agility preview の制約](docs/dxr2.md#capability-probe-update)・[Vulkan NV SER capability probe](docs/nri-vk-vendor-extension.md)・[CPU hybrid primary visibility prototype](docs/game/cpu-hybrid-primary.md)・[D3D12 raster primary visibility probe](docs/dxr-hybrid-primary.md)

CPU と Vulkan の center-ray primary 比較、および Vulkan/D3D12 の raster G-buffer + ray-traced shadow correctness probe は上記の各実験ノートにコマンドと制約を記載。いずれも通常 renderer の既定経路ではなく、center sample や単純化した直接光に限定した検証用経路で、画質/可視性 parity と GPU 時間の結果は別々に扱う。

[Carbon の小規模ビルド・相互運用実験](docs/carbon-experiment.md)

[参照研究の追加差分と採否](docs/source-delta-2026-12-26.md)

[美的レイトレ研究](docs/aesthetic/README.md)

## ビルド

CMake 3.20 以上と C++17 コンパイラを使用する。DXR 版は Windows、DXR 1.1 対応 GPU、Windows SDK、`dxc` が必要。

```powershell
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build
ctest --test-dir build --output-on-failure
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

DXR を使わない場合は `-DRT_ENABLE_DXR=OFF`。DXR 版は `dxc` が見つからないとビルド対象から外れる。
Linux では C++ 版をビルドできる。Python の実行ファイルは仮想環境に合わせて読み替える。

## レンダリングと比較

```powershell
.\build\rt_render.exe scenes/cornell.rt out/cpu.pfm 512 42 8
.\build\rt_dxr.exe scenes/cornell.rt out/gpu.pfm 512 42 8 --wave-stats
.\.venv\Scripts\python.exe tools/reference.py render scenes/cornell.rt out/mi.pfm --spp 4096 --depth 8 --seed 3101
.\.venv\Scripts\python.exe tools/reference.py compare out/cpu.pfm out/mi.pfm
.\.venv\Scripts\python.exe tools/reference.py compare out/gpu.pfm out/mi.pfm
.\.venv\Scripts\python.exe tools/preview.py out/gpu.pfm out/mi.pfm --output out/compare.png
```

引数はシーン、出力、画素当たりサンプル数、シード、最大深度の順。
PFM は線形 RGB で、ヘッダーのscale絶対値を画素値へ適用する。比較はトーンマップ前の値を使う。各出力の `.json` に条件と統計を保存する。
CPU と GPU は乱数生成器が異なるため、両者の画素値は統計的に比較する。

単体プレビュー、AOV付き EXR、カメラ連番から PNG 連番までの短い例:

```powershell
$dir = "out/walkthrough"
New-Item -ItemType Directory -Force $dir | Out-Null
.\build\rt_render.exe scenes/cornell.rt "$dir\still.pfm" 8 42 6
.\.venv\Scripts\python.exe tools/preview.py "$dir\still.pfm" --output "$dir\still.png" --tone-map reinhard
.\build\rt_aov.exe scenes/cornell.rt "$dir\aov"
.\.venv\Scripts\python.exe tools/export_exr.py "$dir\still.pfm" "$dir\still.exr" --aov-prefix "$dir\aov"
.\.venv\Scripts\python.exe tools/turntable.py scenes/cornell.rt --exe build/rt_render.exe --out-dir "$dir\turntable" --frames 2 --spp 1 --seed 50 --depth 2
.\.venv\Scripts\python.exe tools/sequence_png.py "$dir\turntable" --count 2 --output-dir "$dir\turntable-png" --tone-map reinhard
```

`rt_aov` は深度・法線・UVなどの補助 PFM を prefix 付きで出し、`export_exr.py --aov-prefix` がそれらを名前付きチャンネルとして beauty と同じ float32 EXR にまとめる。連番はまず PFM を作り、PNG 変換時に全フレームで同じ露出と階調変換を使う。

OBJ メッシュの `vt` は UV として、面ごとの `vn` は補間法線として CPU/DXR の交差結果へ引き継ぐ。OBJ に UV がない面は三角形のローカル座標を使い、球は緯度経度 UV を使う。

`albedo-map image.pfm` はシーン共通、`albedo-map material image.pfm` は材質別のベースカラー画像を指定する。DXRでは共通マップをレイヤー0、材質別マップを追加レイヤーにしたテクスチャ配列で引く。`normal-map image.pfm` はタンジェント空間法線、`opacity-map image.pfm` は赤チャンネルの不透明度を指定する。`uv-transform material sx sy ox oy` は材質ごとにUVを変換する。PFMの色/不透明度は `[0,1]`、normal mapは `[0,1]` に符号化したタンジェント法線を想定する。UVはwrap。CPU/DXRともベースカラーにボックス生成ミップとray-coneによるLODを使う。法線マップとOBJ補間法線のray-cone footprint内変動を分散として推定し、GGXの粗さへ加えるspecular AAをCPU/DXRで行う（float PFMのため量子化床は引かない）。法線マップは三角形・四角形で有効、球では無効。Opacity maskはしきい値0.35でCPU/DXRの交差候補を棄却する。

OBJ行は `obj material mesh.obj` に続けて任意の行優先3x4アフィン行列12値を指定でき、同じOBJを異なる変換で複数配置できる。行列の平行移動は各行の4列目（例: `1 0 0 tx  0 1 0 ty  0 0 1 tz`）。以前の実装は文書と異なり先頭9値を3x3、最後の3値を平行移動と解釈していたため、その挙動に合わせた既存ファイルは値を並べ直す必要がある。

シーンは `include file.rt` で分割できる。インクルードとアセットの相対パスは、その行があるファイルを基準に解決する。[使い方と対応範囲](docs/scene-includes.md)・[画像のPFM変換](docs/image-to-pfm.md)・[シーン入力診断](docs/scene-check.md)

外部形式は変換して取り込める。[glTF / GLB](docs/gltf-to-rt.md)・[OBJ / MTL](docs/obj-mtl-to-rt.md)・[3MF](docs/3mf-to-rt.md)・[DXF 3DFACE](docs/dxf-to-rt.md)・[VRML](docs/vrml-to-rt.md)・[NFF](docs/nff-to-rt.md)・[GTS](docs/gts-to-rt.md)・[Medit MESH](docs/medit-to-rt.md)・[VTK POLYDATA](docs/vtk-to-rt.md)・[STL](docs/stl-to-rt.md)・[OFF / COFF / NOFF](docs/off-to-rt.md)・[PLY](docs/ply-to-rt.md)・[Mitsuba 3 XML](docs/mitsuba-to-rt.md)。各形式には未対応の材質や構文があるため、リンク先の対応範囲を参照。

[Slang のビルド、MaterialX 公式 SDK による OpenPBR 入力、Kitchen での比較](docs/kitchen-interop.md)。
純金属・拡散・コート・布・平滑ガラスの限定構成をオフラインで変換し、CPU・DXR・Vulkan で読み込める。以下の既存の簡易パーサーとは別に選択する。

`material name materialx file.mtlx nodeName` は MaterialX のliteral `constant`、`add`、`subtract`、`multiply`、`divide`、`power`、`min`、`max`、`absval`、`sqrt`、`floor`、`ceil`、`mix`、`clamp` color/vector3ノードをunlit色として評価する。`mix` の補間係数はliteral float `[0,1]`。`standard_surface` はliteral `base_color`、`specular_roughness`、`metalness` を扱い、非金属GGXへ変換する。省略時のbase_colorは0.8、roughnessは0.2。roughnessは `alpha=clamp(roughness²,0.125,1)` に変換する。metalnessは0だけ対応。接続入力や他のstandard_surface入力は明示的にエラーにする。

CPU は球、平行四辺形、三角形、拡散、理想鏡面、誘電体、面光源、均質・不均質 HG 媒質を扱う。
光源と BSDF の MIS、任意のロシアンルーレット、BVH、媒質の自由行程サンプリングに対応。
`env r g b` の定数環境色と緯度経度 `envmap` はCPU/DXRのmissと後続反射へ加算する。環境マップは水平wrap・極方向clampのバイリニア補間で参照する。CPUの環境光重点サンプリングは `--env-nee` で試せる。既定では無効であり、対応範囲と測定は[環境光の重点サンプリング](docs/environment-importance.md)を参照。
DXR は表面と [不均質 HG 媒質](docs/heterogeneous.md) の単一画像に対応。球は手続き的交差、面と三角形はハードウェア三角形交差を使う。OBJ と上記の変換経路からのメッシュ、および対応範囲を限定した分光描画を扱う。

## DXR 2.0 プレビュー

Agility SDK を固定して CLAS、PTLAS 部分更新と GPU 機能診断をビルドできる。
対応状況、再現手順、Mitsuba 比較、未検証の範囲は [DXR 2.0 の検証](docs/dxr2.md) を参照。

## 実験

```powershell
.\.venv\Scripts\python.exe tools/benchmark.py --backend dxr --spp 512 --repeats 7 --match-budgets
.\.venv\Scripts\python.exe tools/benchmark.py --backend cpu --spp 128 --repeats 3 --match-budgets
.\.venv\Scripts\python.exe tools/make_grid.py out/grid.rt --side 20
.\.venv\Scripts\python.exe tools/bvh_benchmark.py out/grid.rt --repeats 5
.\.venv\Scripts\python.exe tools/numerical_experiments.py
.\.venv\Scripts\python.exe tools/temporal_experiment.py
.\.venv\Scripts\python.exe tools/gaussian_quadrature.py
.\tools\check_sources.ps1
```

`--match-budgets` は同一時間と同一画質を狙う試行を記録する。目標に届かない場合も結果を残す。
GPU 時間は dispatch のタイムスタンプ、CPU 時間は描画ループの経過時間。
構築、転送、起動、保存は別途必要になる。条件と実測は [実験記録](docs/results.md) にまとめる。

### 選択可能な条件

CPU の `--brute` は全形状との交差、`--quantized-bvh` は外向きに量子化した BVH を使う。
CPU の `--light-sampling uniform|power|spatial` は面光源の選択確率を切り替える。
多数光源のシーン生成、Mitsuba 比較、時間・画質の実験は [光源選択の検証](docs/light-sampling.md) を参照。
6 件の参照元からの移植判断は [移植判断](docs/import-review.md) に記録する。
再検証の条件と結果は [参照元の再検証](docs/reference-checks.md) を参照。
`--eager-shadows` は寄与ゼロの影レイも調べる比較用。
`--direct-bound EPS` は直接光の寄与上界が EPS 以下の候補を省き、偏りを許す。
`--direct-budget E` はカメラ経路ごとの省略上界の合計を E 以下に制限する。
固定しきい値と併用できない。検証は [経路誤差予算](docs/direct-budget.md) を参照。
`--no-nee` は CPU で光源の直接サンプリングを無効にする。
`--rr-depth N` はロシアンルーレットの開始深度を指定する。
`--rr-guide T` は光源位置による経路打ち切りを試す。`--rr-depth` が必要。
`--shadow-roulette TAU` は影レイを確率的に省く。検証は [確率的な影の省略](docs/shadow-roulette.md) と
[重要度による経路打ち切り](docs/guided-roulette.md) を参照。
[固定費用の確率配分](docs/cost-aware-roulette.md) は合成例で検証した。
[輸送のトレース推定](docs/transport-trace.md) は多重散乱の診断用に検証した。
[共有指数の境界試験](docs/shared-bounds.md)と[参照元の更新確認](docs/source-review-2026-12-23.md)も記録した。
[誘導場の保存精度と支持](docs/positive-guide.md)を格子で検証した。
DXR の `--wave-stats` は統計の加算を Wave 演算でまとめる。`--no-stats` は統計を無効にする。

## 研究の継続

[参照元と移植状況](docs/research.md#参照元) と [参照したコミット](docs/sources.json) を記録する。
`check_sources.ps1` は GitHub の先端と照合し、変更があれば終了コード 1 を返す。
非公開の参照元を含むため、参照内容と実測値を公開するときは公開可否を確認する。

研究元への Issue は `tools/research_issue.ps1` から作成できる。
Codex 端末に結果を ANSI 色付きで表示する。既存の Issue や PR は
`-Url` で表示できる。色が不要な場合は `-NoColor` を付ける。
新規 Issue 本文には送信元を `From` として付ける。非公開元から公開先へは一般名を使う。
送信元を指定する場合は `-FromRepository owner/repo` を使う。

~~~powershell
.\tools\research_issue.ps1 -Repository owner/repo -Title "検証結果" -BodyFile report.md -Finding Regression
.\tools\research_issue.ps1 -Url https://github.com/owner/repo/issues/123 -Title "検証結果" -Finding Regression
~~~

[局所編集時の影キャッシュの検証](docs/edit.md)

[動的シーンの CPU 履歴再利用と Mitsuba 比較](docs/history.md)

[複数光源の寄与分離・低ランク履歴・影レイ削減](docs/multilight.md)

[Light Linking / Shadow Linking](docs/light-linking.md) · [Light Mix とキーフレーム](docs/light-mix.md)

[不均質ボリュームの省略・求積と間接光の低ランク制御変量](docs/grid-and-cv.md)

[直接光の非遮蔽和を使う残差補正](docs/visibility-cv.md)

[Ray Cone の平面と平面鏡の比較](docs/ray-cone-probe.md)

[一般方向の格子走査と不均質媒質の Mitsuba 比較](docs/heterogeneous.md)
[NanoVDB と既存密度格子の CPU 比較](docs/nanovdb.md)
[OIDN の CPU ノイズ除去](docs/oidn.md)
[描画中の直接発光 AOV](docs/emission-aov.md)
[発光モデル (白熱灯・蛍光灯・LED・ネオン) を描く](docs/emission-lights.md)・[物理的な発光モデルを DXR で高解像度に描く](docs/emission-gpu.md)・[ランプの現実的な形と大きさで光らせる](docs/emission-gallery.md)
[OpenPGL の CPU 誘導](docs/openpgl-cpu.md)・[学習標本の交差再利用](docs/guiding-reuse.md)
[Cornell の誘導点比較](docs/openpgl-cornell-points.md)・[BVH8 の部分順序](docs/near-min.md)
[RTX 3060 の DXR 1.1 検証](docs/dxr-3060.md)
[RTX 3060 の HLSL 簡約](docs/dxr-reductions-3060.md)・[Haar 保存量](docs/haar-codec.md)
[Cornell の空間と履歴の予算](docs/history-step-budget-cornell.md)

[走査の自動選択、空間クラスタと PTLAS の更新率比較](docs/spatial-sweep.md)

[視野別の走査、CLAS 自動整列、分散 PTLAS と GGX 白色炉](docs/adaptive-followup.md)

[DXR 1.2 Opacity Micromap の初期 API プローブ](docs/omm-probe.md)

[GGX の一般粗さ、多重散乱補償、ランク4積分近似と適応精度](docs/rough.md)

[GGX の可視法線、補償との混合、粗さによる選択の3実験](docs/proposals.md)

[視線・粗さ・照明の選択、全画面誤差、画素内層化](docs/lighting.md)

[動的鏡面の再投影、ランク2履歴、起動を除いた常駐DXR測定](docs/mirror.md)

[常駐DXRの非同期読戻し、動的反射、6方式の画素サンプリング](docs/stream.md)

- [多次元 Sobol・Light Tree・DXR 特殊化の比較](docs/transport-sampling.md)
- [Ray Cone と ReSTIR DI の初期検討](docs/restir-di.md)
- [遮蔽付き Light Tree と Sobol 次元・光源方式の自動選択](docs/adaptive-transport.md)
- [共有標本の共分散と履歴の最適混合](docs/history-overlap.md)
- [動的鏡面の履歴混合と再投影誤差の検証](docs/mirror-blend.md)
- [追加レイなしの鏡面誤差推定、CPU Binned SAH・4 分岐 SIMD 比較](docs/bvh15.md)
- [大規模な36灯・起伏床でのSAH bin比較](docs/sah-large-terrain.md)
- [CPU tile・worker 強スケーリング追試](docs/cpu-tile-scale.md)
- [BVH8・AVX2・近距離優先と経路重みの簡約](docs/bvh8.md)
- [BVH8の重複削除・適応走査と式DAGからのHLSL生成](docs/compact-dag.md)
- [球の葉の4並列化と稼働率](docs/simd.md)
- [BVH 葉での三角形 AVX2 packet 比較](docs/simd-triangle-packet.md)
- [固定光路の再生で測るCPU・DXRの改善余地](docs/limits.md)

## 常駐ベンチと単発描画を試す

Release ビルド後にプロジェクト直下から実行する。CPU の併用設定は AVX2 対応機向け。既定の描画設定は維持している。

~~~powershell
# 通常の出力に逆数・面キャッシュ・球の4並列判定を使う
build/rt_render scenes/cornell.rt out/combined.pfm 4 61 5 --camera-strata --sah --avx2 --compact8 --near-auto --reciprocal --cache-faces --sphere4 full 3

# 同じ木で4方式を16ラウンド比較し、全画素を毎回照合する
build/rt_render scenes/cornell.rt out/cpu.pfm 4 61 5 --camera-strata --resident-bvh 16

# DXR で通常版と4式簡約版を31組比較する
build/rt_dxr scenes/cornell.rt out/gpu.pfm 16 107 6 --camera-strata --resident 31 --formula 15
~~~

面光源の外積・面積キャッシュは `--cache-light-geometry`。現状は実験用で、条件と測定値は [固定仕事量の計測](docs/limits.md) に記録した。

PFM の隣に .pfm.json ができる。CPU は resident_bvh_ms の各組が [方式番号, 描画 ms]。
GPU は resident_ms と baseline_ms が [描画 ms, 同期込み ms]、copy_wait_ms は [GPU コピー ms, CPU 待機 ms]。
待機は描画と重なる。GPU 用の --probe は工程の診断専用で、出力を参照画像評価に使わない。
密な球の再現は python tools/bench_resident_bvh.py、Mitsuba 3・DXR 照合は python tools/check_resident_bvh.py。

[36光源での間接レイ・影レイ削減と分散削減](docs/light36.md)。
[独立シードによる最終検証](docs/light36.md#独立シードによる最終検証)で、同一サンプル数と節約時間を追加標本に回した結果を区別する。
[再現手順](docs/light36.md#再現手順)の後に python tools/view_light36.py で Mitsuba・CPU・DXR の比較ページを生成できる。

[CPUレンダラーのworkerスケーリングと動的タイル比較](docs/workers.md)。

[Mitsuba 3 と DXR の収束動画プローブ](docs/convergence-video.md)。

[Intel Embree 4 と独自 BVH8 の比較・導入手順](docs/embree.md)

36灯と10万三角形の床で、CPU 1〜24スレッドとDXRの標本数を比較した。[起動を除いた計測とMitsuba比較](docs/embree.md#常駐cpuワーカー23)を参照。リポジトリ直下で python tools/view_embree.py を実行すると、保存済みの測定から out/embree/report.html を生成できる。

[2026-12-27 所有研究リポジトリ横断レビュー](docs/source-review-2026-12-27.md)
