# Issue #3 影キャッシュの逆引き索引（CPU実験・既定経路外）

fb3718e の `rt_edit`（Cornell 64², 4 spp, depth 8, 初期+追加/移動/削除の3更新, seed 21–29, 固定/独立乱数, τ=0/0.5）に対し、変更領域に触れる shadow segment だけを再交差対象にする逆引き索引を試作した。

- `ShadowHistory` に `buildIndex` / `invalidateByIndex`（scene bounds 上の 16³ 粗グリッドで前フレーム slot をセル登録し、変更 AABB のセルだけ走査）と `invalidateByScan`（従来の全slot走査）を追加。audit は全 slot を再走査する既存経路を維持。
- `rt_edit index` は index build+invalidate 込みの時間を計測（index は毎更新で再構築。永続 index の差分更新は未実装）。`rt_edit`（scan）も同 CSV 列で出力。
- 正しさ: scan/index とも全ケース `wrong=0`、`max_delta=0`、再利用 shadow 本数は基準と一致（`rays + reused == base rays`）。`ctest --test-dir build -C Release --output-on-failure` 16/16 passed。

| 半径 | 乱数 | τ | reuse median | scan 時間比 median | index 時間比 median | index/scan | scan checks | index checks |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 0.05 | 固定 | 0 | 70.8% | 1.037 | 2.317 | 2.23 | 143,959 | 118,530 |
| 0.05 | 固定 | 0.5 | 73.5% | 1.034 | 1.244 | 1.20 | 26,241 | 20,933 |
| 0.35 | 固定 | 0 | 14.2% | 1.062 | 2.321 | 2.19 | 141,599 | 179,206 |
| 0.35 | 固定 | 0.5 | 11.7% | 1.014 | 1.351 | 1.33 | 26,074 | 33,655 |
| 0.05 | 独立 | 0 | 0% | 1.096 | 2.370 | 2.16 | 143,973 | 118,718 |
| 0.35 | 独立 | 0 | 0% | 1.054 | 2.725 | 2.59 | 141,815 | 180,143 |

読み（限定）: index は小球で走査数を 18% 程度減らせるが、index 構築（固定乱数 τ=0 で中央値 ~164–177ms/3更新）と cell 走査のオーバーヘッドで総時間は scan より悪化した。大球では touched cell が増え index checks が scan checks を上回るケースもあり、利得条件は見えない。Cornell 64²/4spp/depth8・球1個の局所編集・CPU のみ・GPU 未測定。永続 index・差分更新・空間分割の改善余地は残るが、現状は既定採用見送り。

再現（Release build）:
```powershell
cmake --build build --target rt_edit -j 8
.\build\rt_edit.exe > out/edit-scan.csv
.\build\rt_edit.exe index > out/edit-index.csv
```
生データ: [edit-scan-index-scan.csv](measurements/edit-scan-index-scan.csv) / [edit-scan-index-index.csv](measurements/edit-scan-index-index.csv)

## 追試: index を 1 回だけ構築する場合（固定レイ列のみ）

`rt_edit index-once` を追加し、固定レイ列（`independent=0`）で frame 1 後に index を 1 回だけ構築、frame 2-4 は invalidate のみ行う条件も測った（独立乱数では ray が変わるため index-once は不適用）。`rt_edit index`（毎更新再構築）より build コストは下がるが、総時間は scan を上回った。

| 半径 | τ | reuse median | scan 時間比 | index-once 時間比 | index-once checks | index build us (median, 3更新合計) | invalidate us |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.05 | 0 | 70.8% | 1.037 | 1.553 | 118,745 | 53,703 | 6,975 |
| 0.05 | 0.5 | 73.5% | 1.034 | 1.134 | 20,882 | 8,721 | 1,444 |
| 0.35 | 0 | 14.2% | 1.062 | 1.852 | 247,928 | 52,296 | 30,781 |
| 0.35 | 0.5 | 11.7% | 1.014 | 1.161 | 30,881 | 8,308 | 4,478 |

この条件では「再構築コストを除いても invalidate だけで scan を上回る」ケースがあり（特に大球で touched cell が粗く checks も増える）、逆引き索引の粒度/構造自体を変えない限り有望でない。生データ: [edit-scan-index-once.csv](measurements/edit-scan-index-once.csv)

## lazy baseline（lookup 時に changed-box を判定、pre-pass なし）

`rt_edit` の既定を元の lazy 挙動（各 shadow lookup で changed-box を判定）に戻し、全slot pre-pass は `scan` オプションに分離した（index 実験の比較用）。Cornell 64² / 4spp / depth8 / 4フレーム / seed 21–29。

| 半径 | 乱数 | τ | lazy 時間比 median | scan-prepass 時間比 median | reuse median |
|---:|---|---:|---:|---:|---:|
| 0.05 | 固定 | 0 | 1.012 | 1.004 | 70.8% |
| 0.05 | 固定 | 0.5 | 1.025 | 1.044 | 73.5% |
| 0.05 | 独立 | 0 | 1.065 | 1.093 | 0.0% |
| 0.05 | 独立 | 0.5 | 1.038 | 1.067 | 0.0% |
| 0.35 | 固定 | 0 | 1.093 | 1.090 | 14.2% |
| 0.35 | 固定 | 0.5 | 1.067 | 1.053 | 11.7% |
| 0.35 | 独立 | 0 | 1.025 | 1.098 | 0.0% |
| 0.35 | 独立 | 0.5 | 1.039 | 1.063 | 0.0% |

lazy/scan-prepass とも安定した短縮は確認できず（同一条件の再測定で 1.0 前後に揺れる）。既定採用見送りの結論は変わらない。生データ: [edit-lazy.csv](measurements/edit-lazy.csv)
