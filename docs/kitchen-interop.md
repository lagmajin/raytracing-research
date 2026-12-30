# Kitchen における Slang と OpenPBR の限定導入

[Vulkan 本体と層材質の追試](#vulkan-本体の-slang-実行と材質特殊化追試)

## 初回の使い分け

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
## Vulkan 本体の Slang 実行と材質特殊化（追試）

上記初回の SPIR-V 単体検証から進め、Kitchen の Vulkan パストレーサー本体を Slang の GLSL 互換フロントエンドでコンパイルし、実機で実行した。glslangValidator は前処理に使い、Slang に不足する SkipAABBs の名前を 512u に置換する。共通 GLSL ソースを維持し、Slang 独自構文への全面書き換えや全オプションの検証はしていない。

~~~powershell
cmake --build out/interop/build --config Release --target rt_slang_vulkan
python experiments/renderer-performance/kitchen_openpbr.py
python experiments/renderer-performance/interop_perf.py vulkan --slang out/interop/build/slang/kitchen.spv --layers
python experiments/renderer-performance/interop_perf.py dxr --slang out/interop/build/slang/kitchen.dxil --layers
python experiments/renderer-performance/interop_perf.py vulkan --slang out/interop/build/slang/kitchen.spv --specialize
~~~

各呼び出し後に out/interop の API 別 JSON を保存する。同じ API の次回起動で上書きする。前節と同じ GPU・解像度・標本設定、ABBA 順、各 64 フレームの中央値を 2 セッション平均。[集計元](kitchen-slang-vulkan.json)。一部 CPU 試験と並行。

| Vulkan 金属の試験 | 従来材質 ms | 金属 ms | 金属 P95 ms |
|---|---:|---:|---:|
| glslang | 7.027 | 9.318 | 10.213 |
| glslang 特殊化 | 6.956 | 9.022 | 9.767 |
| Slang | 8.827 | 9.300 | 10.038 |
| Slang 特殊化 | 8.767 | 9.054 | 9.744 |

--specialize は Kitchen 用のオフライン判定。既知の命令と単純な材質だけなら繊維・木目の方向参照を省き、全 GGX が金属なら種類から反射を決める。複雑な場合は汎用版で描く。tools/slang_kitchen.py OUTPUT.spv --scene FILE.rt でも生成できる。別シーンへの使い回しは禁止。単純材質で Slang が遅く、金属の特殊化は線形 RGB 最大絶対差 1.91e-6 が残るので選択制。コンパイル費用は表に含まない。

| 19 件変換の別試験 | 従来 ms | 変換 ms | 従来との RMSE |
|---|---:|---:|---:|
| Vulkan glslang | 7.218 | 9.583 | 0.15237 |
| Vulkan Slang | 9.136 | 9.579 | 0.15237 |
| DXR DXC | 8.020 | 9.140 | 0.22688 |
| DXR Slang | 7.341 | 8.265 | 0.22688 |
| CPU 12 workers 1 spp 各 1 回 render_ms | 9982.67 | 10272.10 | 0.30607 |

各 API 内で汎用版のコンパイラ間の画素差はゼロ。金属 15 件に加え、Tabletop は拡散下地と IOR 1.5 の GGX コート、Cushion1 は拡散と白い縁反射、RadioGlass は完全透過の平滑誘電体、ChromeHandle は横グラデーション。既存の varnish、fabric、glass への限定変換。Vulkan は軸情報のない布・コートでも余弦標本で層を評価する。重みは 0 または 1、層の同時指定、任意 IOR のコート、粗面透過、繊維内部散乱は対象外。image は線形 RGB PFM の既定 UV、ramplr は両端の定数色を 256×2 PFM にベイクする。端の補間・繰り返しは既存サンプラーに依存。完全な OpenPBR の参照画像との比較ではない。

サブ研究の先頭 286f7942 および最新 Issue の確認で、この変換に追加適用した研究はない。
