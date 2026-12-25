# DXR eager-shadows probe (zero-contribution skip on/off)

Issue #23/#1 関連の小さい確認。通常 inline DXR 経路で `--eager-shadows`（直接光寄与がゼロでも shadow ray を評価）を有効にしたときの dispatch 時間を、既定（ゼロ寄与 shadow skip 有効）と比較した。shadow traversal 自体を消す biased ablation（`docs/dxr-shadow-stage-ablation.md`）とは別で、こちらは実際の shadow ray を余分に実行する。

## 条件

- RTX 4070 Ti / NVIDIA driver 621.47 / Windows 11 / Release `rt_dxr.exe` (DXR 1.1 inline)
- cornell / many_lights / specular（256²/512² 一時 scene）
- 32 spp, max depth 6, `--no-stats --static-no-stats --resident 31`
- 3 seeds (101, 202, 303), mode ごとに同一 process 条件で個別実行
- GPU dispatch timestamp median（AS/PSO/readback 除外）。shadow ray カウンタは `--no-stats` のため計時 run では未収集。

挙動確認（cornell 64², 32 spp, depth 6, seed 101, resident 3, stats 有効）: default `shadow_rays=319776, zero_skipped=107773` / eager `shadow_rays=427549, zero_skipped=0`（eager はゼロ寄与候補も trace する）。

## 結果（GPU dispatch median ms / eager/default）

| scene | 256 def | 256 eager | 256 ratio | 512 def | 512 eager | 512 ratio |
|---|---:|---:|---:|---:|---:|---:|
| cornell | 2.524 | 2.615 | 1.014 (0.864–1.173) | 7.420 | 9.384 | 1.239 (1.175–1.297) |
| many_lights | 1.570 | 1.889 | 1.204 (1.112–1.217) | 6.017 | 5.949 | 0.989 (0.884–1.144) |
| specular | 2.554 | 2.536 | 0.987 (0.810–1.086) | 8.655 | 9.173 | 1.039 (0.995–1.112) |

ratio は seed ごとの eager/default の中央値（括弧内は 3 seed の min–max）。

## 読み（限定）

- この 3-seed probe では比が 1.0 をまたぎ、安定した高速化/悪化は確認できない（cornell 512 は eager が遅いが、many_lights 512 / specular 256 は逆）。ゼロ寄与 skip を外す追加 shadow ray のコストが、この規模・条件ではノイズ/実行ばらつきに埋もれるケースがある。
- 「skip が効いている/いない」の性能結論にはしない。shadow-stage-ablation（visibility を全可視化して traversal を外す biased 上限 26–28%）より直接的な比較ではあるが、seed 数・解像度・scene が小さく、統計的判定には不足。
- 1 GPU / 1 driver / 3 scenes / 2 resolutions / 3 seeds / 固定設定のみ。画質は同一設定なら同じ（eager はゼロ寄与を余分に trace するだけ）だが、この probe では画像比較はしていない。

生データ: [dxr-eager-shadows-256-512.json](measurements/dxr-eager-shadows-256-512.json)
