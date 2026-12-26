# 一般画像を PFM テクスチャへ変換

`tools/image_to_pfm.py` は Pillow が読める静止画像を、このレンダラーの texture/environment 入力で使う PFM に変換します。C++ 側は画像一般形式を直接読まず、RGB の `PF` または単チャンネルの `Pf` PFM を読みます。

```powershell
python tools/image_to_pfm.py textures/albedo.png textures/albedo.pfm
python tools/image_to_pfm.py textures/normal.png textures/normal.pfm --source-space linear
python tools/image_to_pfm.py textures/cutout.png textures/opacity.pfm --channel alpha
python tools/image_to_pfm.py textures/sky.jpg textures/sky.pfm --alpha ignore
```

既定の `--source-space srgb` は 8-bit RGB 値を `[0,1]` に正規化し、IEC sRGB の伝達関数を逆変換して線形 RGB にします。albedo や通常の写真由来環境画像向けです。`--source-space linear` は符号化を行わず、値をそのまま線形値として保存します。normal map など数値データ画像ではこれを使います。出力は `PF` の float32 RGB で、行順は PFM 規約どおり下から格納します。

入力に alpha があるとき、RGB 出力は既定で拒否します。`--alpha ignore` は RGB をそのまま使い alpha を捨てます。`--alpha composite` は線形 RGB で背景へ合成し、背景は `--background R G B` で指定します（既定は線形黒、各値は `[0,1]`）。`--channel alpha` は元の alpha を sRGB 変換せず `Pf` grayscale として保存し、`opacity-map` の入力に使えます。alpha のない画像を `--channel alpha` に渡した場合は全画素を 1 とします。

入力は 8-bit チャンネルの静止画像に限ります。PNG、JPEG、BMP、TIFF など Pillow が読める形式を使えますが、ICC profile は変換しません。数値を sRGB として扱うか linear として扱うかは CLI で指定してください。16-bit/float HDR、EXR、animated/multi-frame 入力は対象外です。EXIF orientation は適用します。PFM の出力先は既定で上書き拒否し、置き換える場合だけ `--overwrite` を指定します。同じ入力への書き込みや dangling symlink 経由の出力は拒否します。

例のシーン指定は次のとおりです。

```text
albedo-map materialName textures/albedo.pfm
normal-map textures/normal.pfm
opacity-map textures/opacity.pfm
envmap textures/sky.pfm 1.5
```

albedo と opacity は `[0,1]`、normal map は `[0,1]` に符号化した tangent-space 法線を想定します。LDR 環境画像からの PFM は線形ですが HDR 情報を持たないため、明るい空や太陽がクリップされた元画像では光源輝度を復元できません。環境マップの露出はシーンの `envmap` scale で調整できます。

CPU と通常の DXR inline 経路では、同じシーンに albedo、normal、environment と opacity の画像を組み合わせられます。opacity は半透明ではなく、0.35 をしきい値とする切り抜きです。DXR の実験的な Opacity Micromap 経路には、この組み合わせを使えません。
