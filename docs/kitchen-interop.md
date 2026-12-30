# Kitchen における Slang と OpenPBR の限定導入

## 使い分け

通常のビルドに SDK は不要。Slang は既存の DXR パストレーサーを Kitchen 用の固定マクロで DXIL にコンパイルし、既存の実行時バリアント切替で使用する。Vulkan は従来の GLSL カーネルで共通の金属式を使用。逆 Rosenblatt 輸送と金属反射を移植した Slang の SPIR-V は spirv-val までで、Vulkan 本体の移植は未完了。

MaterialX 1.39.6 の Python SDK で標準ライブラリと NodeDef を読み、文書の検証後に同名の material 行を置き換える。元ファイルを保持し、相対参照のため出力は同じディレクトリに置く。

- surfacematerial → open_pbr_surface のリテラルまたは constant。線形 RGB、単位範囲。base_metalness=0、specular_weight=0 は拡散に変換。
- base_metalness=1、specular_weight=1 は等方 GGX と RGB Schlick 近似。specular_roughness の二乗が 0.125 未満なら丸め誤差を除き拒否。純金属の角度依存を導入する部分実装で、導体の厳密な Fresnel、多重散乱、混合、コート、画像ノードや色変換には対応しない。
- Kitchen の GGX 15 件を純金属と仮定して入力を生成。実物の材質同定や OpenPBR 参照実装との一致試験は未実施。

## 再現手順

Windows、CMake 3.21 以上、Python 3.11 以上、Vulkan SDK、DXC、Slang 2026.1-52-gc8ddf20bb。既存の Release ビルド build-hybrid-preview-dxr と build-hybrid-preview-vulkan、out/interiors/kitchen/kitchen.rt と外部アセットを使用。ネイティブ実行ファイルは変更後に再ビルドする。

~~~powershell
python -m pip install MaterialX==1.39.6 numpy Pillow
cmake -S . -B out/interop/build -DRT_ENABLE_SLANG=ON -DRT_ENABLE_MATERIALX=ON
cmake --build out/interop/build --config Release --target rt_materialx_check rt_slang_material rt_slang_dxr
spirv-val --target-env vulkan1.2 out/interop/build/slang/material.spv
python experiments/renderer-performance/kitchen_openpbr.py
git archive --format=zip -o out/interop/old.zip 227ce9b shaders include
Expand-Archive out/interop/old.zip out/interop/old
python experiments/renderer-performance/interop_perf.py dxr --legacy out/interop/old --slang out/interop/build/slang/kitchen.dxil
python experiments/renderer-performance/interop_perf.py vulkan --legacy out/interop/old
foreach ($name in 'kitchen','kitchen-openpbr','kitchen-openpbr','kitchen') {
  (Measure-Command { build-hybrid-preview-dxr/Release/rt_render.exe out/interiors/kitchen/$name.rt out/interop/cpu-$name.pfm 1 42 4 }).TotalSeconds
}
~~~

任意のファイルでは python tools/openpbr_scene.py input.mtlx scene.rt converted.rt を使用する。

## 実測

RTX 4070 Ti、621.47、1920×1080、seed 42、深度 4。GPU は 2 walks、Vulkan は area 4。材質順 ABBA、各シェーダーで 5 回のウォームアップ後、8 フレームずつ順序反転して 8 組。表は各セッションの中央値と P95 をそれぞれ 2 回平均した GPU 時間。初期化と保存を除く。旧版は同一ホストで旧シェーダーのみを使用。CPU の単一ワーカー試験が並行しており GPU 負荷の固定はしていない。

| API・材質 | コンパイラ | 中央値 ms | P95 ms | 従来材質との線形 RGB RMSE |
|---|---|---:|---:|---:|
| DXR 旧版 | DXC | 7.637 | 9.015 | 0 |
| DXR 従来 | DXC | 8.120 | 9.198 | 0 |
| DXR 従来 | Slang | 7.537 | 8.172 | 0 |
| DXR 金属 | DXC | 8.179 | 9.576 | 0.010232 |
| DXR 金属 | Slang | 8.175 | 9.783 | 0.010232 |
| Vulkan 旧版 | glslang | 7.252 | 9.622 | 0 |
| Vulkan 従来 | glslang | 7.129 | 9.803 | 0 |
| Vulkan 金属 | glslang | 9.357 | 21.153 | 0.010622 |

[セッション別の数値](kitchen-interop.json) の gpu_ms は P50、P95、P99。compiler_delta は各セッション先頭のシェーダーとの最大絶対差。mse は既存の従来材質の別 seed 参照がある場合のみ算出。材質変更による画像差は品質向上や劣化を直接表さない。DXR の初版では金属フラグによって低粗さ用の標本選択も外れ、RMSE が 0.481 まで増えた。同じ抽選条件に戻した結果が上表。DXC の従来材質の遅延と Vulkan 金属の裾が残るため、Slang と変換は選択制を維持する。

CPU は i7-13700KF、1 worker、1 spp、seed 42、深度 4。新しい実行ファイルで従来材質と金属を比較した。起動から PFM 保存までの 2 回平均は従来 86.959 秒、金属 84.531 秒。変更画素 95098、RMSE 0.036350。GPU とはサンプル数と計測範囲が異なる。各条件 2 回で他の処理も並行していたため、CPU の速度差は参考値。

参照元の確認時点で rendering-research-sub1 の先頭は 286f7942（Gauss-Radau 求積）。この移植には使用せず、未精査の参照記録は進めていない。
