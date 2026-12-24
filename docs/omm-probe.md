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

`--texture` は R32_FLOAT の実テクスチャを mip 0、線形補間、clamp で読む。UV は重心座標の (w1,w2)。各セルを覆う UV 矩形を取り、端点と texel center の折れ点で補間値を評価する。各区画の双線形関数は矩形の隅で極値を取るため、矩形全体の範囲は三角形内部も覆う。閾値0.35から1e-3の余裕を取り、判定できないセルを unknown に残す。余裕はこの検証用で、任意の機器での補間精度保証は未確認。

同じ256本の内部レイについて CPU の補間判定と GPU の結果を照合した。通常の非 OMM ジオメトリでは候補256回、全セル unknown の OMM でも256回、ベイク後は128回。いずれもヒット186本で全結果一致。候補通知は128回減った。BLAS事前見積りは非 OMM が2560 bytes、OMM が3328 bytes、OMM 配列は640 bytes。走査時間の比較は未実施。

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

## 範囲と次の検証

これはAPI接続と透明セルの機能確認で、AnyHitとの速度比較ではない。対象GPU・ドライバー1構成、単一三角形、8レイに限る。既存シーンにはアルファカットアウト経路がないため、通常レンダーの統合はしていない。現状の成果は透明マイクロ三角形を traversal が無視することの機能確認であり、計算節約や性能向上の数値はない。

次段階では、複数 subdivision level の曲線順生成、wrap、ミップと一般画像への対応を検討する。現状は固定2×2画像、mip 0、level 1 に限定する。同じカットアウトで通常の候補判定と OMM の結果一致、配列サイズ・構築費、レイトラバーサル時間を測る。現状の線形アルファの頂点極値判定は一般のテクスチャには適用できない。

D3D12の入力配置、bit順序、RayQueryフラグは [DirectX Raytracing Functional Spec: OMM](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html#opacity-micromaps) を参照。個人ノートの一般化した説明: [OMM初期プローブ](https://github.com/lagmajin/rendering-notes/blob/main/shading/opacity-micromap-first-probe.md)。
