# #59 固定予算で均等配分と pilot 配分を混ぜる

## 条件

既存の [tile_budget_render.py](tile_budget_render.py) の pilot 推定と sample-budget 出力を再利用し、均等8 spp と pilot に基づくタイル別 budget の凸混合率を比較した。各方式は pilot 4 spp + 最終8 spp = 12 spp/画素、64×64で合計49,152 camera samples。rate 0 は pilot sample を推定画像に足すが、最終8 sppは全タイル均等。rate 1 は元の pilot 配分。中間率は整数 largest-remainder 丸めで最終8 sppの総数を固定した。

```powershell
python experiments/game/tile_budget_mix.py `
  --output out/game/tile-budget-mix.json `
  --trials 12 --reference-spp 256 --final-spp 8 `
  --pilot-spp 4 --tile 8 --depth 4
```

Scene は Cornell、CPU renderer、深度4。参照は別 seed 83533/91283 の各256 spp画像の平均。各trialで4個の独立1 spp pilot seedを使い、pilot選択と最終推定の seed は別。rate ごとに同じ trial の pilot と final seed を使って paired 比較した。表の95%区間は12 seedを再標本化し、同じ有限参照へ条件付けた bootstrap。

## 結果

均等直接方式はpilotを使わず12 sppで描画する基準。その他は総sppを同じ12に保つ。

| pilot mix α | 平均 MSE | MSE比95%区間 vs 均等直接 | 平均最悪タイル MSE | 最悪タイル比95%区間 | 平均 process ms（pilot込み） | 最終 budget 範囲 |
|---:|---:|---:|---:|---:|---:|---:|
| 0 | 4.998e-4 | [1.163, 1.201] | 1.531e-3 | [1.211, 1.398] | 122.7 | 8–8 |
| 0.25 | 4.955e-4 | [1.152, 1.192] | 1.345e-3 | [1.042, 1.240] | 122.3 | 7–10 |
| 0.5 | 4.875e-4 | [1.132, 1.174] | 1.143e-3 | [0.906, 1.029] | 127.4 | 5–13 |
| 0.75 | 4.875e-4 | [1.132, 1.175] | 1.100e-3 | [0.856, 1.008] | 123.7 | 4–15 |
| 1 | 4.799e-4 | [1.113, 1.157] | 1.025e-3 | [0.816, 0.928] | 125.7 | 3–17 |
| 均等直接12 spp | 4.228e-4 | 1.000 | 1.181e-3 | 1.000 | 63.1 | 12–12 |

pilot配分を強めると平均最悪タイル MSE は下がり、rate 1 は均等直接方式より13.3%低い。95%比区間も1未満。一方、平均 MSE は全ての混合率で高く、rate 1 は13.5%高い（比区間 [1.113, 1.157]）。process time は pilot と allocation を含み、rate 1 は約1.99倍。sample count を同じにしても、CPU process cost は同じにならない。

## 限界

単一 Cornell scene、単一解像度、12独立 trial。有限参照2画像の平均に条件付けた seed bootstrap であり、参照自体の不確かさは区間に含まれない。scene/seed/タイルサイズが変わった場合や DXR の結果へは一般化しない。この測定では pilot mix は最悪タイルを改善する一方、平均画質とCPU費用を悪化させたため、均等方式の置き換え根拠にはしない。
