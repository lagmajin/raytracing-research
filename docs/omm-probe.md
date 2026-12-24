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

## 範囲と次の検証

これはAPI接続と透明セルの機能確認で、AnyHitとの速度比較ではない。対象GPU・ドライバー1構成、単一三角形、8レイに限る。既存シーンにはアルファカットアウト経路がないため、通常レンダーの統合はしていない。現状の成果は透明マイクロ三角形を traversal が無視することの機能確認であり、計算節約や性能向上の数値はない。

次段階では、実在のアルファテクスチャから正しいOC1曲線順データを生成する処理を用意し、同じカットアウトで AnyHit と OMM の結果一致、配列サイズ・構築費、レイトラバーサル時間を測る。4-state unknown と AnyHit の解決も未実装。

D3D12の入力配置、bit順序、RayQueryフラグは [DirectX Raytracing Functional Spec: OMM](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html#opacity-micromaps) を参照。個人ノートの一般化した説明: [OMM初期プローブ](https://github.com/lagmajin/rendering-notes/blob/main/shading/opacity-micromap-first-probe.md)。
