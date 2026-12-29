# CPU eager-shadows probe (zero-contribution skip on/off)

DXR 側の eager-shadows probe（`docs/dxr-eager-shadows.md`）に対応する CPU 側の小さい確認。`rt_render` の既定（直接光寄与ゼロの shadow ray を skip）と `--eager-shadows`（寄与ゼロでも shadow ray を評価）を比較した。

## 条件

- Windows 11 / Release `rt_render.exe`（同セッションのローカルマシン、CPU 型番は再取得していない）
- cornell / many_lights / specular（scene 既定 64²）
- 32 spp, max depth 6, seed 101/202/303/404/505, workers=1（既定）
- 指標は `rt_render` が出す render loop 時間（ms）。shadow/skipped は stdout カウンタ。画像/MSE 比較は未実施（同一設定なら eager は余分 trace のみの想定だが、この probe では差分確認していない）。

## 結果（中央値, 5 seeds）

| scene | default ms | eager ms | eager/default | shadow default | shadow eager | shadow ratio | skipped/default-candidates |
|---|---:|---:|---:|---:|---:|---:|---:|
| cornell | 152.242 | 168.502 | 1.106 (1.031–1.165) | 319,957 | 427,501 | 1.336 | 25.2% |
| many_lights | 201.263 | 209.560 | 1.054 (1.007–1.075) | 181,416 | 211,333 | 1.165 | 14.1% |
| specular | 151.044 | 157.583 | 1.081 (1.022–1.107) | 287,202 | 352,379 | 1.227 | 18.5% |

括弧は seed ごとの eager/default の min–max。時間とレイ数は各モードの5 seed中央値。比は seed ごとの比の中央値。Issue #129 の確認で、以前の表が同梱JSONと一致していないことが判明したため、上記はJSONから再集計した。元の表の値の由来は未確認。

## 読み（限定）

- この条件では eager（ゼロ寄与も trace）が 5–11% 程度遅い中央値になった。ゼロ寄与 skip は実際に shadow ray 本数を減らしており（14–25% skip）、CPU ではその分の trace コスト削減が素直に出やすい。
- ただし 64²/32spp/5 seeds/単一マシンのみ。scene・深度・spp・並列数・CPU により比は変わりうる。GPU の同種 probe（`docs/dxr-eager-shadows.md`）では比が 1.0 をまたぎ、この CPU 結果を GPU へ一般化しない。
- 画質（MSE）比較は未実施。既定採用/変更の判断材料ではなく、skip のコスト感の CPU 基準点。

生データ: [cpu-eager-shadows-64-32spp.json](measurements/cpu-eager-shadows-64-32spp.json)
