# PFM 連番から PNG 連番を作る

`tools/sequence_png.py` は連続番号の線形 RGB PFM を、`preview.py` と同じ露出・トーンマップ・sRGB 変換で PNG にします。動画エンコーダは呼びません。

```powershell
python tools/sequence_png.py out/turntable --input-pattern frame_{index:04d}.pfm --start 0 --count 36 --output-dir out/turntable-png --exposure 1 --exposure-ev 0 --tone-map reinhard
python tools/sequence_png.py out/turntable --count 36 --output-dir out/turntable-auto --auto-exposure --tone-map reinhard
```

`--input-pattern` と `--output-pattern` は `{index}` を置き換えに使えます。既定の出力名は `frame_0000.png` 形式です。手動露出は `preview.py` と同様に線形倍率 `--exposure` と段数 `--exposure-ev` の積です。トーンマップは `linear`、`reinhard`、`reinhard-luminance` から指定します。通常は全フレームに同じ手動露出を使います。

長い変換でフレーム単位の進行を見たい場合は `--progress` を指定します。既定では完了時の要約だけを表示します。

`--auto-exposure` は全フレームの正の Rec. 709 輝度を一緒に集計し、その幾何平均が 0.18 になる倍率を一度決めて全フレームに適用します。`--auto-target` で正の有限な目標輝度を指定できます（既定値 0.18）。これで連番内の明暗差に応じた露出のちらつきを避けます。画素値は一枚ずつ読み、全画像をメモリに保持しません。全て黒なら露出倍率は 1 です。このオプションは `--exposure`、`--exposure-ev` と併用できません。

完了時の要約には実際に適用した倍率とトーンマップも表示するため、自動露出を使った変換条件をログから確認できます。

PNG を書く前に指定範囲の全 PFM の存在、破損、寸法を確認し、出力名が既存ファイルや dangling symlink と重なる場合、必要な親ディレクトリがファイルや dangling symlink に塞がれている場合は連番全体を拒否します。`--output-dir` 自身またはその祖先に dangling symlink がある場合も、リンク先を作らず拒否します。出力先は入力先とは別のディレクトリを使ってください。

各 PNG はまず同じディレクトリの一時ファイルへ完成させてから出力名を確保するため、画像のエンコード中に失敗しても最終名の不完全な PNG は残しません。既存出力は引き続き上書きしません。ハードリンク非対応のファイルシステムでは、完成済み PNG を排他的に作成した出力へコピーします。
