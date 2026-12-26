# glTF / GLB の静的シーン入力

`tools/gltf_to_rt.py` は glTF 2.0 (`.gltf`、`.glb`) を既存の `.rt` include と OBJ に変換します。出力先はまだ存在しないディレクトリを指定します。失敗時に途中の出力は残しません。

```sh
python tools/gltf_to_rt.py model.glb imported
```

複数シーンを含むファイルは `--scene 1` のように0始まりの番号を指定できます。省略時は glTF の既定シーンを使用します。
一意なシーン名がある場合は `--scene-name interior` でも指定できます。名前が存在しない場合や重複している場合はエラーになり、`--scene` との同時指定はできません。

`imported/scene.rt` を、カメラ・画像サイズ・照明を定義した `.rt` から読み込みます。
glTFにカメラが含まれる場合、親シーンのカメラを使うことを明示して `python tools/gltf_to_rt.py model.glb imported --ignore-cameras` と指定できます。glTFのカメラ設定は出力されません。
複数のモデルを同じシーンに追加するときは、変換時にそれぞれ `--material-prefix chair` のように異なる識別子を指定してください。材質名は親シーンと共有され、重複すると読み込みエラーになります。

```text
size 640 480
camera 0 1 4 0 0 0 0 1 0 45
env 0.2 0.2 0.2
include imported/scene.rt
```

選択された glTF scene の静的メッシュと親子ノード配置を読みます。外部 buffer、base64 data URI、GLB の BIN chunk、interleaved buffer、インデックス、頂点法線、`TEXCOORD_0`、複数メッシュ・材質に対応します。TRIANGLES、TRIANGLE_STRIP、TRIANGLE_FAN を表裏を保持して三角形に展開し、インデックスの有無を問わず読みます。ストリップとファンの正確に面積ゼロの接続用三角形は除去します。配置は `.rt` の OBJ 行列として保持します。UV は glTF と同じ上端原点です。

材質は `baseColorFactor` を線形の拡散色に近似します。base color の PNG/JPEG テクスチャは外部ファイル、data URI、GLB の bufferView から読み込み、sRGBから線形PFMに変換します。この変換には Pillow と NumPy が必要です。対応サンプラーは REPEAT と線形フィルタ、UV は `TEXCOORD_0` です。metallic、roughness、両面設定は既定では再現しません。その他のテクスチャ、頂点色、透明材質、発光材質、未対応の必須拡張、圧縮メッシュ、sparse accessor、スキニング、モーフ、アニメーション、glTF カメラは未対応で、検出時にはエラーにします。カメラは親シーンで指定してください。対応範囲外の任意属性は無視します。OBJローダーの制約により、ローカル空間で極小の三角形はエラーになります。TRIANGLES の退化面もエラーです。信頼できない巨大ファイルに備え、各 buffer は256 MiB、展開後の頂点・三角形はそれぞれ100万個までに制限します。

ベースカラーテクスチャの `KHR_texture_transform` は offset と非ゼロ scale に対応し、CPU/DXR共通の材質 `uv-transform` に変換します。負の scale と REPEAT の組み合わせも使えます。回転、ゼロ scale、`TEXCOORD_0` 以外の指定は検出して拒否します。変換後に親シーンから同じ材質へ共通 normal/opacity マップを追加した場合、それらにもこの材質UV変換が適用されます。glTF の他のテクスチャや拡張への一般対応ではありません。

`--pbr-approx` を指定すると、`metallicFactor=1` の材質をCPU/DXR共通の着色 GGX として出力し、glTF の `roughnessFactor` から `alpha=max(0.125,roughnessFactor²)` に変換します。ベースカラーのテクスチャがあれば材質色へ線形RGBで乗算し、上記のUV変換も反映します。シーン共通の `albedo-map` は従来どおりGGXには適用されず、GGXにテクスチャを使う場合は材質名を指定します。省略時はglTF規定の metallic/roughness としてそれぞれ1を使います。既存GGXはglTFの金属BRDFそのものではなく、Fresnelやエネルギー補償の違いがある近似です。`metallicFactor=0` は従来どおり拡散のみで、誘電体の鏡面反射とroughnessは再現しません。0と1の中間metallic、metallicRoughnessTexture、両面設定は明示的にエラーにします。0.125未満のalphaは切り上げられ、滑らかな金属の見え方も近似です。指定しない場合の既存のdiffuse出力は変わりません。

```sh
python tools/gltf_to_rt.py model.glb imported --pbr-approx
```

`--emissive-approx` は、不透明・片面・テクスチャなしの非ゼロ `emissiveFactor` を、同じ線形RGB値を持つ発光専用 `light` 材質へ変換します。生成した面はCPU・DXRの面光源として扱われます。glTFでは発光面も材質によって外光を反射できますが、変換後の面は発光専用で反射しません。したがって正確なglTF材質の再現ではありません。発光テクスチャ、base colorテクスチャを併用した発光面、両面発光、透明材質、発光強度などの材質拡張は拒否します。`--pbr-approx` と併用した場合も、発光面は反射より発光専用の近似を優先します。指定がない場合は従来どおり非ゼロの発光材質を拒否します。

```sh
python tools/gltf_to_rt.py model.glb imported --emissive-approx
```

DXRでは材質別 albedo 画像は最大255枚、各辺4096画素までです。大きさが異なる画像はテクスチャ配列に合わせて再サンプリングするため、CPUと完全には一致しない場合があります。
