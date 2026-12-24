# DXR 1.2 Opacity Micromap の初期 API プローブ

DXR 1.2 の Opacity Micromap（OMM）配列と、OMM にリンクした BLAS を作る独立プローブを追加した。既存レンダラーには結線せず、`build-agility` で `rt_omm_probe.exe` をビルド・実行する。

## 実装

- OMM は subdivision level 1、4マイクロ三角形の OC1 2-state 形式。入力は `0x05`（曲線順で頂点0・頂点1側を不透明、中央・頂点2側を透明）。
- 三角形1枚の OMM BLAS と TLAS を作り、SM 6.9 `RayQuery<..., RAYQUERY_FLAG_ALLOW_OPACITY_MICROMAPS>` で8本照会する。
- DXR 1.2未対応機器では `omm_supported=0` を返す。Agility SDKと対応DXCがある場合は専用シェーダーをビルドする。
- D3D12標準APIと手書きの入力データを使用した。NVIDIA OMM SDKの実装ソースは取り込んでいない。

実行:

```powershell
cmake -S . -B build-agility -G Ninja `
  -DRT_AGILITY_SDK_DIR=V:/dev/raytracing-research/build-agility/deps/sdk `
  -DRT_OMM_DXC_DIR=V:/dev/raytracing-research/build-agility/deps/dxc/build/native
cmake --build build-agility --target rt_omm_probe -j 8
.\build-agility\rt_omm_probe.exe
```

RTX 4070 Ti、Windows SDK 10.0.26100、Agility preview 1.722、DXC 1.10.2605.37-preview で確認した。

```text
omm_supported=1 array_bytes=640 blas_bytes=3328 subdivision=1 states=2 pattern=vertex0_vertex1_opaque rays=8 hits=4 misses=4 cpu_mask=independent verify=ok
```

CPU側ではレイ位置から三角形の重心座標を復元し、level 1の4領域（頂点0、中央、頂点1、頂点2）を独立分類して `0x05` の該当bitを読む。中央と頂点境界にはレイを置かない。8本のRayQuery結果はこのCPU計算と一致した。`array_bytes` と `blas_bytes` は GetRaytracingAccelerationStructurePrebuildInfo の事前見積りで、実割当てや圧縮後の使用量ではない。

## 線形アルファの4状態ベイク

`rt_omm_probe.exe --affine` は頂点アルファ `(0, 1, 0)` と閾値 `0.35` から OC1 4-state を生成する。重心座標上で線形なアルファの最小・最大値は各セルの頂点で得られる。閾値をまたぐセルを unknown とし、RayQuery の候補で頂点1の重みを閾値と比較して確定する。unknown の透明・不透明ヒントはセルの平均値で選ぶ。

RTX 4070 Ti で `states=4 packed=154 rays=8 hits=2 candidates=6 cpu_mask=independent verify=ok` を確認した。CPU の直接アルファ判定と一致した。2状態モードの候補数は0だった。候補数はこの8レイに限り、速度測定ではない。

## 2×2 アルファテクスチャの保守的なベイク

`--texture` は R32_FLOAT の実テクスチャを mip 0、線形補間、clamp で読む。UV は重心座標の (w1,w2)。各セルを覆う UV 矩形を取り、端点と texel center の折れ点で補間値を評価する。各区画の双線形関数は矩形の隅で極値を取るため、矩形全体の範囲は三角形内部も覆う。閾値0.35から5e-3の余裕を取り、判定できないセルを unknown に残す。余裕はこの検証用で、任意の機器での補間精度保証は未確認。

同じ256本の内部レイについて CPU の補間判定と GPU の結果を照合した。通常の非 OMM ジオメトリでは候補256回、全セル unknown の OMM でも256回、ベイク後は128回。いずれもヒット186本で全結果一致。候補通知は128回減った。BLAS事前見積りは非 OMM が2560 bytes、OMM が3328 bytes、OMM 配列は640 bytes。この256本の試験では走査時間を比較していない。後述の GPU 計測を参照。

~~~powershell
build-agility/rt_omm_probe.exe --texture-no-omm
build-agility/rt_omm_probe.exe --texture-baseline
build-agility/rt_omm_probe.exe --texture
~~~

## GPU 走査時間の比較

`--bench` は65536レイを1 dispatchで照会し、ウォームアップ後に64回反復する。256種類のレイ位置を繰り返す。GPU timestamp は各 dispatch 後の UAV barrier を含み、AS構築・CPU転送・読戻しを除く。RTX 4070 Ti、driver 621.47、方式の順序を乱した15試行の中央値。

| 方式 | 候補/256レイ | GPU ms/dispatch |
|---|---:|---:|
| 非 OMM | 256 | 0.009424 |
| 全 unknown OMM | 256 | 0.009792 |
| ベイク OMM | 128 | 0.008256 |

非 OMM 比で約12.4%短縮。GPU 上で構築も64回反復し、各回の UAV barrier を含めた中央値は非 OMM の BLAS が0.042896 ms、ベイク OMM の配列が0.007904 ms、BLAS が0.044288 ms。合計構築費の試行中央値はそれぞれ0.042896、0.052288 msだった。差0.009392 msを走査1 dispatchの節約0.001168 msで割ると、約9 dispatchで GPU 構築差を回収する試算になる。CPU ベイク・割当・転送・更新は含めていない。

単一三角形、同じ小画像、非常に高いキャッシュ再利用の測定で、実シーンでの速度向上は未確認。構築タイミングも同一入力・出力を再利用した条件である。

~~~powershell
.venv/Scripts/python.exe tools/bench_omm.py --trials 15 --output docs/measurements/omm-texture-gpu.json
~~~

[生データ](measurements/omm-texture-gpu.json)

## 細分化レベルと候補・構築費

`--level 0..5` は UV 格子を三角形に分け、各セル中心の重心座標から OC1 曲線順のインデックスを計算する。重複と欠落を CPU で検査し、各セルを覆う矩形でアルファ範囲を求める。インデックスの考え方は [Vulkan 仕様の参照アルゴリズム](https://docs.vulkan.org/refpages/latest/refpages/source/VK_KHR_opacity_micromap.html#_reference_code) と [DXR の符号化](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html#opacity-micromap-encoding)を参照した。

128×128の折り返し格子で16,384本を照会し、非 OMM の GPU ヒットマスクと全レベルで完全一致した。理想的な CPU 双線形補間は閾値付近40本で GPU と異なった。補間精度は実装に依存する。5e-3 の余裕は今回の試験条件で採用し、一般の機器での保証は未検証。

RTX 4070 Ti、65536レイ/dispatch、64反復、各レベル7試行。GPU時間は barrier 込み中央値。構築合計は OMM 配列と BLAS の試行中央値で、CPU 費用は含まない。

| level | 候補/16384 | 生入力 bytes | OMM配列見積り bytes | 非 OMM ms | OMM ms | OMM構築合計 ms | 回収dispatch試算 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 16384 | 1 | 640 | 0.009504 | 0.009888 | 0.051568 | 回収なし |
| 1 | 8192 | 1 | 640 | 0.009504 | 0.008336 | 0.052176 | 9 |
| 2 | 6144 | 4 | 640 | 0.009504 | 0.008048 | 0.052320 | 7 |
| 3 | 3072 | 16 | 640 | 0.009504 | 0.007584 | 0.056544 | 8 |
| 4 | 1536 | 64 | 640 | 0.009504 | 0.007520 | 0.053552 | 6 |
| 5 | 768 | 256 | 768 | 0.009504 | 0.007104 | 0.060992 | 8 |

回収回数は各レベルの構築差を走査差で割り切り上げた値。非 OMM の構築中央値は試行群ごとに変動する。生入力の小サイズとドライバー配列サイズは別の指標である。単一三角形を反復する高キャッシュ再利用条件であり、実シーンの最適レベルは未確定。

~~~powershell
.venv/Scripts/python.exe tools/check_omm_levels.py --output docs/measurements/omm-level-validation.json
.venv/Scripts/python.exe tools/bench_omm.py --level 5 --trials 7 --output docs/measurements/omm-level-5.json
~~~

[検証結果](measurements/omm-level-validation.json)・[level 0](measurements/omm-level-0.json)・[level 1](measurements/omm-level-1.json)・[level 2](measurements/omm-level-2.json)・[level 3](measurements/omm-level-3.json)・[level 4](measurements/omm-level-4.json)・[level 5](measurements/omm-level-5.json)

## 複数三角形での OMM 共有

`--tiles 16` は 16×16 に配置した256三角形を一つの BLAS に格納する。全三角形は同じ UV 対応とアルファ画像を使い、32 bit の OMM index で同じ配列エントリを参照する。レイは各三角形内の同じ256位置を照会する。level 0〜5 の各 GPU ヒットマスクは非 OMM の65,536レイと一致した。

RTX 4070 Ti、65536レイ/dispatch、64反復、9試行の中央値。

| level | 非 OMM ms | OMM ms | 非 OMM 構築 ms | OMM+BLAS 構築 ms | 回収dispatch試算 |
|---:|---:|---:|---:|---:|---:|
| 1 | 0.010128 | 0.008976 | 0.101120 | 0.108224 | 7 |
| 3 | 0.010128 | 0.008384 | 0.099072 | 0.112176 | 8 |
| 5 | 0.010128 | 0.007936 | 0.101376 | 0.114528 | 6 |

同一の小画像と共有マップを繰り返す高キャッシュ再利用条件。実シーンの遮蔽、異なる UV・材質・ミップ、AnyHit シェーダーの実費、CPU ベイクと転送は含まない。回収回数は GPU 構築差と走査差からの試算。

~~~powershell
.venv/Scripts/python.exe tools/check_omm_levels.py --tiles 16 --output docs/measurements/omm-tiles-validation.json
.venv/Scripts/python.exe tools/bench_omm.py --tiles 16 --level 5 --trials 9 --output docs/measurements/omm-tiles-5.json
~~~

[GPU マスク検証](measurements/omm-tiles-validation.json)・[level 1](measurements/omm-tiles-1.json)・[level 3](measurements/omm-tiles-3.json)・[level 5](measurements/omm-tiles-5.json)

## 範囲と次の検証

独立した API・ベイク・走査プローブに加え、Agility rendererへ `--omm-demo`、`--alpha-cutout`、`--omm-alpha` の明示 opt-in 経路を結線した。RTX 4070 Ti と driver 621.47 の1構成でマスク照合とGPU timestampを記録したが、renderer経路は合成2×2 alpha textureと各三角形共通のbarycentric UVだけである。通常経路は既定のまま残し、実材質・任意UVへ自動適用しない。AnyHit比較は合成cutout・固定ray配置で、CPUベイク・転送を含む全費用や実シーンの速度向上は未確認。

独立probeはlevel 0〜5、mip 0、合成画像と限られたUV変換、renderer結線はlevel 1の2×2 textureに限定する。次はmaterial/mesh UVの入力、異なる画像でのOMM共有条件、mip選択・更新、CPUベイクと転送込みの総費用を検証する。GPU補間の閾値近傍には機器依存の差があり、5e-3の余裕は今回の構成で照合した値である。

## DXR renderer への traversal 結線デモ

独立プローブで確かめた OMM 配列を Agility renderer の通常 RayQuery 経路にも結線した。`rt_dxr_agility` を OMM 対応 DXC 1.10.2605.37-preview で作ると `pathtrace_omm.dxil` を生成する。実行時に `--omm-demo` を指定した場合だけ Tier 1.2 adapter を選び、level 1 / OC1 2-state の `0x05` micromap 1枚を作り、quad BLAS の全三角形へ index buffer でリンクする。RayQuery は `RAYQUERY_FLAG_ALLOW_OPACITY_MICROMAPS` で作成する。標準 `rt_dxr` ではこのフラグを拒否する。

このデモはアルファテクスチャの実装ではない。各三角形で頂点0側と頂点1側のmicrotriangleを不透明、中央と頂点2側を透明にする固定診断マスクで、すべてのquad表面と面光源にも適用される。透明領域を通るRayQueryが進むこと、既定経路を変えずにOMM BLASを選べることを確認するためのAPI統合である。画像は意図的に変化するので画質比較や性能優位の主張には使わない。

再現:

```powershell
cmake -S . -B build-agility
cmake --build build-agility --target rt_dxr_agility -j 8
build-agility/rt_dxr_agility.exe scenes/cornell.rt build-agility/omm-demo.pfm 1 17 4 --no-stats --omm-demo
```

RTX 4070 Ti / driver 621.47 で成功し、JSON は backend `DXR 1.2 OMM demo`、OMM array resource width 640 bytes を報告した。64×64 Cornell、1 spp、seed 17、depth 4で、通常経路に対し 2,560 pixels が1e-6を超えて変化した。相対RMSE 0.7302はマスク適用による意図した差で、参照画質誤差ではない。GPU dispatch / AS build 時刻は単発診断値なので比較しない。標準 `rt_dxr` での指定はAgility build限定エラーになった。

[renderer結線の実行条件と出力統計](measurements/omm-runtime-demo.json)

### 2×2 alpha texture による cutout parity

`--alpha-cutout` は OMM を使わず、通常の非opaque triangle candidateを同じ2×2 R32_FLOAT textureで判定する比較経路。`--omm-alpha` は同じGPU alpha判定を保守的にベイクした level 1 OC1 4-state OMMへリンクする。不透明/透明と確定したセルはmicromapで処理し、unknownセルだけRayQuery candidateとして同じ線形clamp textureをsampleしてthreshold 0.35でcommitする。各三角形のUVは重心座標の (w1,w2) に固定した。

RTX 4070 Ti / driver 621.47、64×64 Cornell、1 spp、seed 17、depth 4で両renderer経路を描画した。PFMは全成分で一致（最大絶対差0、RMSE 0、relative L2 0）。独立OMM probeは同じalpha入力をCPU判定へ照合し、256 rayで非OMM候補256・all-unknown OMM候補256・ベイク済みOMM候補128、全方式186 hit、不一致0だった。したがってこの固定プローブでは候補通知を128/256 (50%) 減らしつつmaskを保った。renderer全体の時間短縮や他UVへの一般化は示さない。

```powershell
build-agility/rt_dxr_agility.exe scenes/cornell.rt build-agility/alpha-base.pfm 1 17 4 --no-stats --alpha-cutout
build-agility/rt_dxr_agility.exe scenes/cornell.rt build-agility/alpha-omm.pfm 1 17 4 --no-stats --omm-alpha
build-agility/rt_omm_probe.exe --texture-no-omm
build-agility/rt_omm_probe.exe --texture-baseline
build-agility/rt_omm_probe.exe --texture
```

[renderer parityとprobe候補数](measurements/omm-alpha-renderer.json)。統合範囲は合成2×2 texture、固定threshold、全quad三角形で共有するbarycentric UVに限る。面光源にもcutoutを適用するため、任意scene向けのmaterial/UV機能としてはまだ扱わない。GPU dispatch値は一回計測の診断値で、方式間の性能比較に使っていない。

D3D12の入力配置、bit順序、RayQueryフラグは [DirectX Raytracing Functional Spec: OMM](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html#opacity-micromaps) を参照。個人ノートの一般化した説明: [OMM初期プローブ](https://github.com/lagmajin/rendering-notes/blob/main/shading/opacity-micromap-first-probe.md)。

## Repeat アドレスと UV 境界

`--wrap` は UV を `2 * (w1,w2) + (0.125,-0.375)` とし、線形 repeat サンプラーで mip 0 を読む。ベイクでは各セルの重心座標矩形を UV に写し、周期をまたぐすべての texel center と矩形端を列挙する。各区画の双線形補間の極値を隅で評価するため、三角形を覆う矩形の範囲を保守的に評価できる。固定変換の範囲を対象にした実装で、任意の UV 変換への一般化は未実施。

GPU 非 OMM のヒットマスクと level 0〜5 の各マスクを16,384レイで比較し、全レベルで不一致0。CPU の理想補間と GPU は閾値付近6本で異なった。ベイクの5e-3余裕は今回の GPU で検証した値で、他機種での精度保証はない。

256三角形共有、level 5、65,536レイ/dispatch、64反復、7試行の GPU 中央値は非 OMM 0.010064 ms、全 unknown 0.010624 ms、ベイク 0.009440 ms。非 OMM 比で0.000624 ms、約6.2%短縮。構築合計は0.102448 msから0.114032 msで、差を走査差で割った回収試算は19 dispatch。CPU ベイクと転送は含まない。小画像と同一マップの共有を繰り返す条件で、実シーンの性能は未確認。

```powershell
.venv/Scripts/python.exe tools/check_omm_levels.py --wrap --output docs/measurements/omm-wrap-validation.json
.venv/Scripts/python.exe tools/bench_omm.py --wrap --tiles 16 --level 5 --trials 7 --output docs/measurements/omm-wrap-tiles-5.json
```

[マスク検証](measurements/omm-wrap-validation.json)・[GPU 計測](measurements/omm-wrap-tiles-5.json)

## 実際の AnyHit shader との比較

`--texture-anyhit` は非 OMM 三角形を DXR の raytracing pipeline に置き、AnyHit shader で同じ R32_FLOAT texture、linear sampler、cutoff 0.35 を使う。透明交差は `IgnoreHit()` し、opaque intersection は ClosestHit で記録する。`--texture-no-omm` の inline RayQuery と `--texture-baseline` の全 unknown OMM は別の比較方式として残した。

まず単一三角形の256 rayで AnyHit、非 OMM RayQuery、unknown OMM、baked OMM を CPU の独立 alpha mask と照合した。全方式で186 hit、不一致0。AnyHit は全256交差で shader 候補を処理し、baked level 1 OMM は128候補だった。wrap UV の AnyHit も CPU mask と一致した。

RTX 4070 Ti、driver 621.47、wrap UV、level 5、256三角形、同一アルファ画像を共有、65,536 ray/dispatch、64反復、方式を乱した15試行の中央値。各方式の候補と hit mask は CPU 判定に照合済み。

| 方式 | 候補/dispatch | GPU ms | GPU 構築 ms (OMM+BLAS) |
|---|---:|---:|---:|
| 非 OMM RayQuery | 65,536 | 0.010080 | 0.099312 |
| 全 unknown OMM | 65,536 | 0.010640 | 0.115232 |
| 実際の AnyHit shader | 65,536 | 0.017504 | 0.095200 |
| ベイク OMM | 8,192 | 0.009440 | 0.115088 |

ベイク OMM はこの条件の AnyHit より1 dispatchあたり0.008064 ms短く、候補数を87.5%減らした。15回の paired GPU time 差（AnyHit − OMM）の平均は0.008768 ms、bootstrap 95%区間 [0.008054, 0.009572]。GPU 構築費の中央値差0.019888 msを中央値の走査差で割った回収試算は3 dispatch。CPU ベイク・入力転送・PSO作成、実シーンの hit 分布は含まない。反復の多い同一 cutout での GPU 計測であり、一般の scene でこの短縮率になるとは限らない。

```powershell
build-agility/rt_omm_probe.exe --texture-anyhit
.venv/Scripts/python.exe tools/bench_omm.py --wrap --tiles 16 --level 5 --trials 15 --output docs/measurements/omm-anyhit-compare.json
```

[比較計測と試行ごとの値](measurements/omm-anyhit-compare.json)。

### アルファ分布を変えた初期比較

`--alpha-pattern` で mixed（既定）、checker、opaque、transparent の2×2 R32_FLOAT入力を選べるようにした。ベイク、GPU texture、CPU独立判定が同じ配列を使う。level 5、wrap UV、256三角形共有、65,536 ray/dispatch、64反復、7 interleaved trials の結果:

| pattern | OMM候補 | OMM候補削減 | AnyHit GPU ms | OMM GPU ms | GPU-only回収dispatch試算 |
|---|---:|---:|---:|---:|---:|
| mixed | 8,192 | 87.5% | 0.017616 | 0.009424 | 3 |
| checker | 9,216 | 85.94% | 0.017632 | 0.009424 | 3 |
| threshold | 65,536 | 0% | 0.020656 | 0.010640 | 2 |
| opaque | 0 | 100% | 0.017456 | 0.007248 | 2 |
| transparent | 0 | 100% | 0.017488 | 0.006064 | 2 |

全方式の hit mask は各試行で CPU 判定に一致した。threshold は cutoff 0.35 の ±0.001 を使い、5e-3 の保守幅により全セルが unknown で候補削減は0%。それでも AnyHit RTPSO より unknown OMM RayQuery の走査が短かったため、この時間差を候補削減の効果とは解釈できない。全 opaque/transparent では OMM が候補を0にできる一方、AnyHit は全交差で起動する。GPU構築差を走査差で割った回収試算で、CPU bake、入力転送、PSO作成は含まない。2×2画像と固定レイ集合の予備測定であり、実シーン、より高周波の画像、異なるUV・レイ密度での一般化は未確認。再現例は `.venv/Scripts/python.exe tools/bench_omm.py --wrap --tiles 16 --level 5 --alpha-pattern checker --trials 7 --output docs/measurements/omm-anyhit-checker.json`。全試行値: [checker](measurements/omm-anyhit-checker.json)・[threshold](measurements/omm-anyhit-threshold.json)・[opaque](measurements/omm-anyhit-opaque.json)・[transparent](measurements/omm-anyhit-transparent.json)。

### 分割レベルによる AnyHit 比較の変化

同じ RTX 4070 Ti / driver 621.47、wrap UV、256三角形共有、65,536 ray/dispatch、64反復で level 1・3・5 をそれぞれ7回インターリーブ計測した。各 dispatch の結果は CPU mask と照合され、全試行で `verify=ok`。このベンチの固定 alpha pattern では level 1 の OMM は候補を除外できず、level 3 は20,480候補（68.75%減）、level 5 は8,192候補（87.5%減）だった。

| level | AnyHit GPU ms | OMM GPU ms | paired 平均差 ms (AnyHit−OMM) | paired bootstrap 95% | OMM+BLAS構築 ms | GPU-only回収dispatch試算 |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.017664 | 0.010656 | 0.006939 | [0.005488, 0.008315] | 0.115200 | 1 |
| 3 | 0.017584 | 0.010688 | 0.007392 | [0.006885, 0.008375] | 0.118672 | 3 |
| 5 | 0.017616 | 0.009424 | 0.009269 | [0.008103, 0.011513] | 0.114768 | 3 |

回収試算は同じ試行の GPU 構築中央値差を、GPU走査の中央値差で割って切り上げた値。level 1 は候補削減がないのに走査差が出ているため、階層・実装経路差を含むこのマイクロベンチ固有の結果として扱う。level 3/5 の傾向もこの固定画像とレイ集合だけで、alpha 分布、UV、hit率、動的更新を変えた一般化は未検証。7試行は初期の比較であり、level 1/5 には高い外れ値もある。各試行の生データ: [level 1](measurements/omm-anyhit-level-1.json)・[level 3](measurements/omm-anyhit-level-3.json)・[level 5](measurements/omm-anyhit-level-5.json)。

### Checker pattern の clamp UV 比較

同じ checker pattern を clamp UV で level 1/3/5 と比較すると、OMM候補は32,768 / 14,336 / 3,328（50% / 78.125% / 94.92%減）だった。AnyHit/OMM の GPU中央値は 0.017616/0.008944、0.017632/0.008736、0.017600/0.008080 ms。構築費差を走査差で割る GPU-only 回収試算はいずれも2 dispatch。repeat UV の level 5 は9,216候補（85.94%減）だったため、この入力・レイ集合ではアドレス方式が候補割合を変えた。level 1/3/5 は clamp UV、256三角形共有、65,536 ray/dispatch、64反復、各7 interleaved trials。再現値: [level 1](measurements/omm-checker-clamp-level-1.json)・[level 3](measurements/omm-checker-clamp-level-3.json)・[level 5](measurements/omm-checker-clamp-level-5.json)。

### Repeat UV の周波数で OMM 候補をどこまで減らせるか

2×2 checker textureを使い、UV=`uvScale × (w1,w2) + (0.125,-0.375)`、repeat sampler、level 5、256三角形共有、65,536 ray/dispatchで倍率1/2/4/8/16を比較した。ベイクはUV矩形内の全texel-center折れ点を含めてbilinear alphaの上下界を計算し、cutoff 0.35と5e-3の安全幅で確定できないセルをunknownにする。各倍率でlevel 0〜5、checker pattern、4×4 triangle tilesのGPU hit maskをnon-OMMと照合し、不一致は全30組で0だった。同じ全level検証をmixed patternでも行い、追加30組も不一致0。checker検証JSONは [scale 1](measurements/omm-wrap-scale-1-checker-validation.json)・[scale 2](measurements/omm-wrap-scale-2-checker-validation.json)・[scale 4](measurements/omm-wrap-scale-4-checker-validation.json)・[scale 8](measurements/omm-wrap-scale-8-checker-validation.json)・[scale 16](measurements/omm-wrap-scale-16-checker-validation.json)。倍率別benchmark JSONは [scale 1](measurements/omm-wrap-scale-1-benchmark.json)・[scale 2](measurements/omm-wrap-scale-2-benchmark.json)・[scale 4](measurements/omm-wrap-scale-4-benchmark.json)・[scale 8](measurements/omm-wrap-scale-8-benchmark.json)・[scale 16](measurements/omm-wrap-scale-16-benchmark.json)。RTX 4070 Ti / driver 621.47、GPU timestamp、dispatch内64回、方式順を混ぜた15試行。

| UV scale | candidate / 65,536 | 削減率 | non-OMM GPU ms | baked OMM GPU ms | paired時間比 non-OMM / OMM [p05–p95] | OMM GPU-only回収試算 |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 3,584 | 94.53% | 0.010112 | 0.008336 | 1.213 [1.211, 1.215] | 10 dispatch |
| 2 | 9,216 | 85.94% | 0.010112 | 0.009456 | 1.068 [1.065, 1.072] | 26 dispatch |
| 4 | 24,576 | 62.50% | 0.010112 | 0.010736 | 0.942 [0.875, 0.943] | 回収せず |
| 8 | 65,536 | 0% | 0.010112 | 0.010672 | 0.948 [0.945, 0.949] | 回収せず |
| 16 | 65,536 | 0% | 0.010128 | 0.010720 | 0.946 [0.943, 0.970] | 回収せず |

UV周波数が上がると、level 5でもunknownが増えて候補削減が消えた。scale4は候補を62.5%減らしてもGPU timestampではnon-OMMより遅く、candidate数だけでは速度を決められない。scale1/2の回収dispatchはGPU構築差を走査差で割った試算であり、CPU bake・転送・PSO費用は含めない。15回の同一GPU・同一合成textureに限った結果で、実材質、UV歪み、異なるテクスチャ共有、画面全体の時間には一般化しない。`--uv-scale` は検証プローブ専用で、rendererのmaterial UV対応を追加したものではない。
