# PFM から OpenEXR への出力

`tools/export_exr.py` は線形 RGB PFM を float32 の OpenEXR に変換します。表示用のトーンマップや sRGB 変換は行わないため、負値と 1 を超える値も保持します。

```powershell
python tools/export_exr.py out/render.pfm out/render.exr
python tools/export_exr.py out/render.pfm out/render-with-aovs.exr --aov-prefix out/aov
python tools/export_exr.py out/render.pfm out/render-with-aovs.exr --aov-prefix out/aov --overwrite
python tools/export_exr.py out/render.pfm out/render-guides.exr --denoise-prefix out/guide
```

既定では既存のEXR出力を上書きしません。置き換えが意図された場合だけ `--overwrite` を指定します。入力PFMと同じパスへの出力は常に拒否します。エンコードは同じディレクトリの一時EXRへ行い、完了した場合だけ出力先へ移動するため、書き込み失敗時に既存EXRを途中データで置き換えません。

2 つ目の例は `<prefix>.json` が宣言する AOV を追加します。CPU `rt_aov` と DXR `--probe 7` の出力を扱えます。JSON が無い従来形式では depth/normal/uv の3ファイルを読み込みます。ID ファイルは JSON が `primitive_id` と `material_id` の両方を宣言した場合だけ追加します。

`--denoise-prefix` は CPU/DXR `--denoise-aov PREFIX` の二つのPFMを読み、beautyと同じEXRへ `albedo.R/G/B` と `normal.X/Y/Z` レイヤーを追加します。両PFMが必要で、beautyと同じ寸法、有限float32値であることを検査します。これは画素ごとの一次交差ガイドであり、`rt_aov` の中央レイ属性セットとは別契約です。`--aov-prefix` と同時には指定できません。

今回の契約チェック記録は [EXR denoise guide contract check](exr-guide-contract-check.md) を参照してください。実 EXR round tripにはMitsubaが必要です。

現行 `rt_aov` のメタデータが示す3ファイル `<prefix>.position.pfm`、`<prefix>.geometric_normal.pfm`、`<prefix>.albedo.pfm` が揃っている場合、さらに `position.X/Y/Z`、`geometric_normal.X/Y/Z`、`albedo.R/G/B` を加えます。値はPFMの軸・行順を保った線形 float32 です。albedo は PNG 表示用の sRGB ではなく、EXRでは線形値のまま保持します。メタデータが新セットを宣言しているのにファイルが欠ける、セットが部分的にしかない、またはいずれかの寸法が beauty と異なる場合はエラーです。

旧5チャンネルの `rt_aov` JSON は深度・法線・UVだけを持つ従来入力として扱います。metadata がない従来prefixでも同じ3つの PFM があれば出力できます。metadata の `files` に基本3チャンネルが記載されている場合、3件すべてが揃い、各名前が標準suffixと一致することを確認します。誤ったファイル名や部分的な記載は、誤ったPFMを拾わないようエラーにします。新3ファイルはmetadataがなくても3つ揃っていれば追加されますが、1つまたは2つだけならエラーです。metadata が旧チャンネルセットを明示している場合、隣に残った未記載の新PFMは揃っていても部分的でも使いません。古いprefixに残った別レンダーのファイルを混ぜないためです。

全入力は共有 `tools/pfm.py` で読み、線形 float32 のまま格納します。AOV を指定した場合は各画像の寸法を beauty と照合し、JSON寸法は整数型であること、RGB形状と有限値も検査します。出力先ディレクトリは作成しますが、出力が入力 PFM と同じパスになる指定は拒否します。実装は既存の Mitsuba 3 Bitmap OpenEXR writer と NumPy を使い、新しい依存を追加しません。`tests/export_exr_cli.py` は Mitsuba で読み戻し、各レイヤーの軸順・値、旧形式、セット欠損・寸法不一致、およびエンコーダー失敗時の既存出力保護を確認します。

## uint32 ID AOV

IDメタデータは`primitive_count`と`material_count`、または`materials`配列の宣言を必須とし、読み込み時にID範囲も検査します。

ID は JSON が little-endian uint32、row-major、top-to-bottom と宣言する raw sidecar (`.primitive.u32le`, `.material.u32le`) から読みます。各 uint32 を2つの float32 チャンネルへ分けます。`hi16 = id >> 16`、`lo16 = id & 65535` で、両方とも float32 で正確に表現できます。チャンネル名は `primitive_id.hi16/lo16` と `material_id.hi16/lo16` です。逆変換は `(uint32(hi16) << 16) | uint32(lo16)` です。通常のID2面に対してEXR内では4面となり、非圧縮のIDデータ量は8から16 byte/画素へ増えます。圧縮後サイズや速度改善は測定していません。

これは独自の可逆チャンネル規約で、Cryptomatte 互換ではありません。Cryptomatte のハッシュ、manifest、複数透明層、合成ソフトの picker 連携を持たず、既存の first-hit ID を格納します。名前との対応には隣接する JSON が必要です。Redshift の Cryptomatte は別形式として説明されています（[Maxon公式資料](https://help.maxon.net/c4d/2026/en-us/Content/html/Cryptomatte.html)）。

`python tests/export_exr_id_cli.py` は fake Bitmap writer でマルチチャンネル配列、ID復元、denoise guideのチャンネル名・値、JSON検査、上書き保護を検証します。これは実 EXR の encode/decode 往復を検証しません。そちらは Mitsuba が導入された環境で `python tests/export_exr_cli.py` を実行してください。
