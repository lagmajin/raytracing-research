# PFM から OpenEXR への出力

`tools/export_exr.py` は線形 RGB PFM を float32 の OpenEXR に変換します。表示用のトーンマップや sRGB 変換は行わないため、負値と 1 を超える値も保持します。

```powershell
python tools/export_exr.py out/render.pfm out/render.exr
python tools/export_exr.py out/render.pfm out/render-with-aovs.exr --aov-prefix out/aov
python tools/export_exr.py out/render.pfm out/render-with-aovs.exr --aov-prefix out/aov --overwrite
```

既定では既存のEXR出力を上書きしません。置き換えが意図された場合だけ `--overwrite` を指定します。入力PFMと同じパスへの出力は常に拒否します。エンコードは同じディレクトリの一時EXRへ行い、完了した場合だけ出力先へ移動するため、書き込み失敗時に既存EXRを途中データで置き換えません。

2 つ目の例は `rt_aov` が出力した `<prefix>.depth.pfm`、`<prefix>.normal.pfm`、`<prefix>.uv.pfm` を追加します。EXR のチャンネル名は RGB の `R`, `G`, `B`、深度の `depth`、法線の `normal.X/Y/Z`、UV の `uv.U/V` です。深度は PFM の R チャンネルを保存します（rt_aov 出力では RGB に同じ深度値が入ります）。UV の B と uint32 ID は追加しません。ID を float に変換すると整数を正確に表せない場合があるためです。

現行 `rt_aov` のメタデータが示す3ファイル `<prefix>.position.pfm`、`<prefix>.geometric_normal.pfm`、`<prefix>.albedo.pfm` が揃っている場合、さらに `position.X/Y/Z`、`geometric_normal.X/Y/Z`、`albedo.R/G/B` を加えます。値はPFMの軸・行順を保った線形 float32 です。albedo は PNG 表示用の sRGB ではなく、EXRでは線形値のまま保持します。メタデータが新セットを宣言しているのにファイルが欠ける、セットが部分的にしかない、またはいずれかの寸法が beauty と異なる場合はエラーです。

旧5チャンネルの `rt_aov` JSON は深度・法線・UVだけを持つ従来入力として扱います。metadata がない従来prefixでも同じ3つの PFM があれば出力できます。metadata の `files` に基本3チャンネルが記載されている場合、3件すべてが揃い、各名前が標準suffixと一致することを確認します。誤ったファイル名や部分的な記載は、誤ったPFMを拾わないようエラーにします。新3ファイルはmetadataがなくても3つ揃っていれば追加されますが、1つまたは2つだけならエラーです。metadata が旧チャンネルセットを明示している場合、隣に残った未記載の新PFMは揃っていても部分的でも使いません。古いprefixに残った別レンダーのファイルを混ぜないためです。

全入力は共有 `tools/pfm.py` で読み、線形 float32 のまま格納します。AOV を指定した場合は各画像の寸法を beauty と照合し、JSON寸法は整数型であること、RGB形状と有限値も検査します。出力先ディレクトリは作成しますが、出力が入力 PFM と同じパスになる指定は拒否します。実装は既存の Mitsuba 3 Bitmap OpenEXR writer と NumPy を使い、新しい依存を追加しません。`tests/export_exr_cli.py` は Mitsuba で読み戻し、各レイヤーの軸順・値、旧形式、セット欠損・寸法不一致、およびエンコーダー失敗時の既存出力保護を確認します。
