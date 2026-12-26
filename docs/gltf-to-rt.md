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

材質は `baseColorFactor` を線形の拡散色に近似します。base color の PNG/JPEG テクスチャは外部ファイル、data URI、GLB の bufferView から読み込み、sRGBから線形PFMに変換します。この変換には Pillow と NumPy が必要です。対応サンプラーは REPEAT と線形フィルタ、UV は `TEXCOORD_0` です。metallic、roughness、両面設定は再現しません。その他のテクスチャ、頂点色、透明材質、発光材質、必須拡張、圧縮メッシュ、sparse accessor、スキニング、モーフ、アニメーション、glTF カメラは未対応で、検出時にはエラーにします。カメラは親シーンで指定してください。対応範囲外の任意属性は無視します。OBJローダーの制約により、ローカル空間で極小の三角形はエラーになります。TRIANGLES の退化面もエラーです。信頼できない巨大ファイルに備え、各 buffer は256 MiB、展開後の頂点・三角形はそれぞれ100万個までに制限します。

DXRでは材質別 albedo 画像は最大255枚、各辺4096画素までです。大きさが異なる画像はテクスチャ配列に合わせて再サンプリングするため、CPUと完全には一致しない場合があります。
