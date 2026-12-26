# PFM の表示と比較

`tools/preview.py` は線形 RGB の PFM を sRGB PNG に変換します。入力一つなら単独プレビュー、二つなら従来どおり Render / Reference / Abs diff の横並び画像を作ります。

```powershell
python tools/preview.py out/render.pfm --output out/display.png
python tools/preview.py out/render.pfm --output out/bright.png --exposure-ev 1 --tone-map reinhard-luminance
python tools/preview.py out/render.pfm out/reference.pfm --output out/compare.png --exposure 1 --diff-scale 5
```

`--exposure` は従来の線形倍率（既定値 1）です。`--exposure-ev` は段数で、倍率に `2**EV` を掛けます。`--auto-exposure` は入力画像の正の Rec. 709 輝度の幾何平均を 0.18 に合わせる簡易自動露出です。`--auto-target` で目標輝度を変更できます（正の有限値、既定値 0.18）。この指定は `--auto-exposure` と併用します。黒画像では倍率 1 のままです。

`--tone-map linear` は負値を 0 にクランプしてそのまま表示域へ写し、範囲外をクリップします。`reinhard` は各 RGB 成分に `x/(1+x)` を適用する従来方式です。`reinhard-luminance` は Rec. 709 輝度に同式を適用し、RGB 比を保つよう色成分を一緒に縮小します。いずれもその後に IEC sRGB の区分的な伝達関数で符号化します。線形値 1 は linear モードで 255、Reinhard モードで約 188 になります。

有限な値でも露出が非常に大きいと中間演算が浮動小数点の範囲を超えることがあります。Reinhard は 1 より大きい入力で逆数形を使い、白へ収束する結果を保ちます。8-bit 化では最終的に 1 より大きい線形値を白へクリップするため、sRGB 変換より前に 1 へ制限して不要な overflow を避けます。

比較表示の差分パネルは従来どおり線形入力の絶対差に `--diff-scale` を掛け、表示値にクリップします。非常に大きい有限スケールで中間積がオーバーフローしても、表示上の白へのクリップを保ち、不要な数値警告は出しません。PFM の NaN / Infinity、RGB 以外の形状、比較画像の寸法不一致、入力と同じ出力パスはエラーです。出力先ディレクトリは必要に応じて作成します。

PNG は同じディレクトリの一時ファイルに最後まで書いてから出力先へ置き換えます。書き込み中に失敗した場合、既存の完成 PNG はそのまま残ります。
出力パスがシンボリックリンクの場合はリンク先を更新し、リンク自体は維持します。
