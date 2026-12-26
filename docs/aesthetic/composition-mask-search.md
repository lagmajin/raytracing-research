# 被写体マスクを使った構図候補の限定探索

## 目的と分離

Issue #39 の構図探索を、カメラ位置の小さな orbit / dolly 候補と見切れ検査に限定して試した。`scenes/studio.rt` は調整用、別の屋外シーンは評価用。評価側の結果で候補を選んだり、調整側の設定を変えたりしていない。出力は opt-in 実験だけで、既定レンダラーの camera やシーンには触れない。

各役割につき有効候補は4つ（基準、左右 orbit ±12°、距離を 1.12 倍にした dolly out）。さらに失敗診断として距離 0.52 倍の dolly in を1つ出す。yaw、焦点距離、注視点は探索していない。

## 再現コマンド

```powershell
.venv/Scripts/python.exe experiments/aesthetic/run_composition_mask_search.py
```

既定値: CPU `build/rt_render.exe`、beauty 128×80 / 24 spp、seed `20261230`、depth 6、EV 0、`reinhard-luminance`。マスクは 512×320 / 4 spp、ネイティブFOVに対応する広角参照FOVは120°。候補のbeauty scene/PFM/PNGと、マスク用の派生scene/PFM/二値PNGは `results/aesthetic/composition-mask-pilot-v6/` に保存する。renderer、シーン、出力先、width、spp、seed、depth、orbit角度は CLI で変更可能。非空の出力先を上書きしない。

## マスクと採用規則

マスク用シーンでは、studio の plinth / teal / gold / coral / porcelain、屋外の stone / ochre / blue / pale だけを白い diffuse 材質にし、他の材質を黒くする。発光面は光源として残すので主題材質が照らされ、黒い形状は主題の後ろにあれば遮蔽として残る。PFM の輝度 0.02 超を主題画素とする。これは形状IDではなく、指定材質を白黒に置換して作った可視画素マスク。

可視率は、同じ camera pose の120°マスクで得た主題画素のうち、ネイティブFOVに対応する中央の角度ウィンドウに入る割合。画素密度、広角投影、サンプルノイズの影響を含む近似的な screen-space 被写体カバー率で、三次元表面積の可視率ではない。広角参照マスクがフレーム端に触れたら分母が切れているため値は信頼しない。ネイティブマスクで外周1%帯に主題画素が触れる場合は `touches_frame_edge=true` と記録する。

暫定の採用規則は `estimated_visible_fraction >= 0.70` かつフレーム端に接触しないこと。これは見切れを減らす機械的な足切りであり、構図の好みや中心配置を評価しない。

## 観測

| シーン / 候補 | 可視カバー率 | フレーム端 | beauty render s | 2×mask render s |
| --- | ---: | --- | ---: | ---: |
| studio 基準 | 86.6% | なし | 0.78 | 2.14 |
| studio orbit left | 85.3% | なし | 0.90 | 1.97 |
| studio orbit right | 87.9% | なし | 0.88 | 2.01 |
| studio dolly out | 90.3% | なし | 0.83 | 1.93 |
| outdoor 基準 | 74.6% | なし | 0.66 | 1.72 |
| outdoor orbit left | 73.6% | なし | 0.64 | 1.75 |
| outdoor orbit right | 74.5% | なし | 0.75 | 1.91 |
| outdoor dolly out | 77.3% | なし | 0.69 | 1.74 |

8つの通常候補で各々ルールを通過した。近い2候補の自動重複排除は実装していないので、出力は探索範囲内の候補集合であり、視覚的に異なる案を保証しない。固定ROI輝度などの画像代理値は JSON にあるが、これを候補順位や好み判定には使わない。

この実行で beauty 描画の合計 wall time は 8.05 秒、各候補のネイティブ / 広角マスク2枚の合計は 20.62 秒、全30描画はおよそ 28.67 秒。CPU、解像度、spp、画面上の形状量に依存する測定で、他機器の性能値ではない。

## 失敗例

距離 0.52 倍の dolly in は両シーンでマスクが端に接触し、採用から外れた。studio は可視カバー率 38.4%、outdoor は 55.6%。studio の画像では左の coral sphere が画面外へ切れ、outdoor でも主題範囲がフレーム端に達する。屋外は数値閾値 70% より低いので、端に触れたか否かに関わらず不採用になる。

この検査は壁への侵入を検出しない。広角参照の画素比は投影モデル、マスクの材質割り当て、FOV、低 spp に依存する。マスク外にある物体や重要な負の空間を美的に評価せず、被写体IDはこの二つの作例専用である。候補画像を人に見せた評価は未実施で、選好や構図品質は未評価。
