# 金属ハイライトの照明角と表示コントラスト

## 目的と条件

Issue #44 に沿い、studio の金色 GGX 球の線形レンダーで物理照明変更と表示段階の多尺度コントラストを別々に比べた。材質値、カメラ、露出、トーンマップは固定。キー面だけを中心回りに 20° 傾けた候補は面積 7.0、発光 RGB `(21,17,12)`、中心位置を保つため、光源面積や emission 強度の変更を含まない。

金属ROIは画面座標の矩形 `[0.51, 0.08, 0.68, 0.31]`。金球を中心にした手指定領域で、輪郭segmentationではなく少量の周辺画素も含む。32-bit線形PFMは各候補を 160×100 / 128 spp で、seed `20261232` と `20261233` の独立2回ずつ描画。表示は EV 0、`reinhard-luminance`。

表示候補は基準、キー角度変更、基準PFMの後処理フィルタ（fine sigma 1 px / gain 0.25、coarse sigma 4 px / gain 0.15）、強いgain（1.5 / 0.75）の失敗診断。フィルタは表示線形輝度に二つの高周波差分を加えてから、RGBの比率を保って再スケールする。

## 再現

```powershell
.venv/Scripts/python.exe experiments/aesthetic/run_metal_angle_contrast.py
.venv/Scripts/python.exe -m unittest experiments.aesthetic.test_metal_angle_contrast -v
```

派生scene、4つのPFM、代表PNG、contact sheet、noise / highlight /処理時間指標は `results/aesthetic/metal-angle-contrast-pilot-v4/`。CLI はscene、renderer、幅、spp、seed、depth、角度、filter gainを指定できる。空でない出力先は上書きしない。

## 観測結果

同一scene・異seedの表示線形画像RMSEをサンプルノイズの粗い proxy とした。基準のROI repeat-seed RMSE は 0.0254。基準seedと20°照明候補のROI RMSEは 0.0305、比は 1.20。照明角による差はノイズ床を少し上回る程度で、ハイライト変化をこの条件だけから強く結論できない。

| 条件 | 金属ROI平均輝度 | p95 | ROI白飛び率 | 全体白飛び率 | ROI seed-noise RMSE比 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 基準物理照明 | 0.1711 | 0.7000 | 15.94% | 0.62% | 1.00 |
| キー面 20° | 0.1571 | 0.6997 | 15.30% | 0.59% | 1.03* |
| 表示多尺度 contrast | 0.1710 | 0.7312 | 15.94% | 0.62% | 1.18 |
| 強いcontrast失敗例 | 0.1860 | 0.8689 | 18.52% | 0.99% | 1.96 |

`*` 角度候補の独立2seed RMSE は 0.0261 / 基準 0.0254。強いcontrastは基準PFMの両seedに同じ表示処理を別々に適用してから比較した。角度候補の平均値は同一seed画像から、repeat-seed列はノイズ測定用。

物理レンダー時間は4本で 5.25–5.78 秒/本、合計約 22.2 秒。表示処理とPNG保存は候補ごとに約 1.7–15.3 ms、mild 3.7 ms、failure 3.6 ms。いずれもこのCPU・160×100・128 spp 条件の実測で、GPUや高解像度性能を示さない。

## 失敗例と分離条件

強いcontrastでは pre-clamp 輝度が `-0.307..1.095` となる画素が 9.48%。画面端の黒つぶれ側にhaloを作り、金属ROI p95 を 0.7000 から 0.8689、white-clip率を 15.94% から 18.52% へ上げた。seed間ROIノイズRMSEも 1.96倍。specular highlight と画像ノイズを同時に強める危険を示す診断。

ここでは studio 一場面・同じ材質・一つのキー角度だけを見た。別の評価sceneは用意せず、2つ目のseedはノイズ推定用に限る。表示コントラストは物理反射を変えず、物理照明の結果と混ぜてはいけない。ROIのp95、飽和、RMSEは視認性や好みの代理量にとどまり、反射の質感評価を直接測らない。人間の選好は未評価。
