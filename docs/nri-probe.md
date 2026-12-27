# NRI API 初期化とレイトレ capability probe

`rt_nri_probe` は NRI の選択したバックエンドを初期化し、選ばれた API、既定 adapter 名、NRI version、ray tracing tier と `RayTracingInterface` の取得可否を一行で表示する小さな導入確認用 probe。レンダーパイプライン、AS 構築、描画は行わない。

## ビルド

通常の CMake 3.20 ビルドは NRI を fetch せず、既存ターゲットに変更はない。オプションを有効にした場合だけ CMake 3.30 以上を要求し、NRI v192 のリリースコミット `cb3ab322b64ae5bfe8587154a6ef3b1459fdd415` を CMake FetchContent で取得して静的にビルドする。

```powershell
cmake -S . -B build-nri-probe -G "Visual Studio 18 2026" -A x64 -DRT_ENABLE_NRI_PROBE=ON
cmake --build build-nri-probe --config Release --target rt_nri_probe
build-nri-probe/Release/rt_nri_probe.exe d3d12
build-nri-probe/Release/rt_nri_probe.exe vk
```

Windows x64 では D3D12 と Vulkan の両バックエンドをビルドする。NRI v192 の Windows 要件に従い、Windows SDK と Vulkan SDK が必要。NRI の Agility SDK 1.620.2 と D3D12Core.dll はオプション有効時に取得され、probe 出力フォルダーの `D3D12` 配下に配置する。現状、Windows ARM64/ARM64EC と Win32 は configure 時に拒否する。非 Windows では Vulkan backend のみをビルドし、`d3d12` 選択はエラーにする。Windows x64 の `auto` は D3D12、それ以外の platform の `auto` は Vulkan を選ぶ固定の platform default で、初期化に失敗しても別 API へ fallback しない。API を省略したときも `auto` と同じ。

NRI は指定 API の既定 adapter を選ぶ。この probe は adapter 選択 UI や複数 GPU の列挙・比較はせず、実際に作られた device の名前を表示する。Windows では MSVC generator を使用する。別 compiler の組み合わせは未検証。

```text
nri_probe=ok api=D3D12 device="..." nri_version=192 rt_tier=1 rt_interface=available ray_pipeline=available ray_query=unavailable
```

`rt_tier` は NRI の `DeviceDesc::tiers.rayTracing`。0 は未対応、1以上なら RT pipeline が利用可能。tier 1 は ray query を含まず、tier 2以上で NRI は ray query capability も示す。`ray_pipeline` と `ray_query` は対応 tier と `RayTracingInterface` の両方が利用可能な場合だけ `available` と表示する。GPU、driver、OS runtime によってはデバイス作成に成功してもレイトレ tier が0になりうる。
probe は API とデバイスの初期化・報告に成功すれば、レイトレ未対応でも終了コード0を返す。終了コード1は NRI device/interface 初期化失敗、2は引数または未ビルド API の選択ミス。

## 実機確認

Windows x64、NRI v192、NVIDIA GeForce RTX 4070 Ti で MSVC Release build を確認した。`d3d12` は `api=D3D12`、`vk` は `api=VK` を報告し、どちらも `rt_tier=3`、ray tracing interface / pipeline / query が `available`、終了コード0。これは初期化と capability の確認であり、描画や性能の測定結果ではない。

## 調査した経路

NRI v192 は `DeviceCreationDesc::graphicsAPI` で backend を指定し、`nriCreateDevice`、`nriGetInterface`、`CoreInterface::GetDeviceDesc` でデバイスと能力を確認できる。`NRIRayTracing.h` は acceleration structure、ray tracing pipeline、dispatch interface を共通形で定義し、native object の注釈も `ID3D12Resource*` と `VkAccelerationStructureKHR` の両方を明記する。NRI はレイトレ API を D3D12 と Vulkan に提供するが、実際の利用可否はデバイスの capability tier に依存する。

NRI の公式 [v192 release](https://github.com/NVIDIA-RTX/NRI/releases/tag/v192) は 2026-11-12 の安定版で、commit は [cb3ab322](https://github.com/NVIDIA-RTX/NRI/commit/cb3ab322b64ae5bfe8587154a6ef3b1459fdd415)。NRI [README](https://github.com/NVIDIA-RTX/NRI/blob/v192/README.md) は CMake 3.30+ と Windows SDK 10.0.20348+ を案内する。NRISamples の [build instructions](https://github.com/NVIDIA-RTX/NRISamples/blob/main/README.md) は Windows で Windows SDK と Vulkan SDK の両方を要求し、[sample list](https://github.com/NVIDIA-RTX/NRISamples/blob/main/README.md#samples) には `RayTracingTriangle` と `RayTracingBoxes` がある。

NRISamples の CMake は共通 HLSL を ShaderMake から D3D12 用 DXIL と Vulkan 用 SPIR-V に別々にコンパイルする。DXIL は DXC、SPIR-V は Vulkan SDK 側 DXC の経路を指定している（[NRISamples CMakeLists](https://github.com/NVIDIA-RTX/NRISamples/blob/main/CMakeLists.txt#L804-L875)、[ShaderMake README](https://github.com/NVIDIA-RTX/ShaderMake/blob/main/README.md)）。この probe ではシェーダーや描画をまだビルドしない。

## 次の小さい段階

1. probe 出力と起動失敗を D3D12/Vulkan それぞれ記録し、validation diagnostics を確認する。
2. その後にだけ NRI `RayTracingTriangle` の最小 BLAS/TLAS と trace dispatch を別ターゲットで試し、既存 `rt_dxr` / `rt_render` の処理には接続しない。
3. backend ごとの shader bytecode、barrier、AS memory、readback の差を明示してから、renderer integration の判断を行う。
