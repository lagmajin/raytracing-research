# 独立フィルムバッチの合成

`tools/merge_films.py` は線形 RGB の PFM を、各バッチの spp で加重平均します。PFM ごとの `.pfm.json` から spp を自動で読み、sidecar に幅と高さがあれば PFM ヘッダーとも照合します。DXR sidecar は現在幅と高さを記録しないため、PFM ヘッダーと他入力との比較で寸法を確認します。renderer sidecar がない場合や重みを明示したい場合は、入力と同じ順で `--spp` を指定します。

```powershell
python tools/merge_films.py out/seed1.pfm out/seed2.pfm --output out/merged.pfm --stderr out/merged.stderr.pfm
python tools/merge_films.py out/a.pfm out/b.pfm --spp 64 128 --output out/merged.pfm
```

平均は spp 重み付きの逐次更新 `mᵢ = mᵢ₋₁ + (xᵢ − mᵢ₋₁)nᵢ/(Σⱼ≤ᵢnⱼ)` です。合成結果は線形 RGB の float32 PFM として保存し、負値や 1 を超える値をトーンマップしません。入力ごとに読み込みと float64 加算を逐次行うため、画像の作業メモリはバッチ数に比例しません。この更新順を `progressive.py` も共有します。

`--stderr` は独立バッチ平均からの per-pixel / per-channel 標準誤差推定を別 PFM に出します。K 個のバッチ平均 `xᵢ` と spp `nᵢ` に対し、`m = Σnᵢxᵢ/N`、`s² = Σnᵢ(xᵢ−m)²/(K−1)`、`SE = sqrt(s²/N)` を使います。これは各バッチの画素サンプルが互いに独立で、共通の分散を持つという前提での pooled 推定です。独立性を画像から保証することはできないため、異なる seed の使用を確認し、同じ seed が sidecar に記録されていれば拒否します。シードが異なっても、共有履歴、相関したサンプラー、同じ固定サンプルなどで結果が相関する場合、標準誤差は過小評価され得ます。

寸法は全 PFM 間と sidecar 間で照合します。sidecar の spp と寸法は JSON 整数、seed は非負の JSON 整数として検証し、小数や真偽値を丸めて重みに使うことはしません。sidecar の seed が重複する入力は、明示 `--spp` を使っても拒否します。`variable_spp: true` の film は画素ごとのサンプル数が異なるため、単一の一様な加重値では正しく合成できず拒否します。破損データ、同じ入力の重複、入力と同じ出力パスも拒否します。標準誤差は最低 2 バッチが必要です。
