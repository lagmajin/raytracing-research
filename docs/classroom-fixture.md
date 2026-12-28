# Classroom の点光源と照明パス診断

[前回](classroom-stream.md)の入力、Windows、RTX 4070 Ti、Vulkan Release、1920×1080、48 spp、4バウンス、Standard。rt_projected_vk と rt_nri_vk_gbuffer_probe をビルドし、変換は Blender 4.3 bpy で実行。

```
python experiments/renderer-performance/blender_geometry.py main.blend room.rt --cycles-room --cycles-nodes --openings --point-fixtures
python experiments/renderer-performance/classroom_vk.py room.rt day.png --standard --gpu-nodes --fixture-mode day --paired-tree --frames 48 --bounces 4 --resolve cuda
python experiments/renderer-performance/classroom_vk.py room.rt audit.png --standard --gpu-nodes --fixture-mode diag --frames 48 --bounces 4 --resolve box
python experiments/renderer-performance/classroom_passes.py audit.pfm passes
```

## 入力と近似

- point は6灯のインスタンスと廊下1灯の位置、半径、エネルギーを取得。5000 K は線形RGB近似。天井は半径0.18 m、強度20、Smooth 1、廊下は半径0.08 m、60 W。中心方向で反射を評価し強度を距離二乗と Smooth の和で割る。影は投影円板の1標本。代用四角形は点光源モードのカメラ・影から除き、二次レイでは最初の代用面を通過する。近接する複数の代用面やガラスの重なりは未対応。
- Blender のシェードは影なしの発光面。shell は追加の薄層近似で、光学厚0.34、散乱アルベド0.94、内部に戻る率0.45から、直進透過と多重散乱後の脱出を合算。実測材質ではない。day は影の終点を手前の円板に移すため、器具内部の遮蔽を見落としうる。
- day は Classroom 用の調整。右窓に近い拡散面の開口抽選を最大18%から32%に上げ、継続と MIS の PDF を更新。右開口の二次以降の空の倍率を0.56から0.68相当にした。天井の配光は上向き余弦 μ に対して 0.45(1−μ)+3.3 max(−μ,0)²。球面平均1の近似で、実測 IES ではない。全一次標本から階層抽選し、面・点の可視性評価を共通化。第2散乱以降は8×8タイルで乱数を共有するルーレットで経路ごとの生存率を補正。近傍相関と局所ノイズに注意。

## [時間と画質](measurements/classroom-fixture.json)

同一常駐シーンの旧 tree と新方式を交互に先行させ、初回を除く6組の GPU 時間を比較。構築、転送、最終CUDA OIDNを除く。RMSE は Cycles 64 spp に対する表示RGB。

|版|旧 ms|新 ms|時間比中央値|全景|天井|机|右窓|
|---|---:|---:|---:|---:|---:|---:|---:|
|p17base|—|—|1|26.771|14.520|24.616|25.339|
|p17point|474.47|774.17|1.633|24.362|20.250|26.272|23.557|
|p17shell|481.62|809.65|1.677|24.333|19.089|26.542|23.683|
|p17fast 配光調整前|476.22|401.31|.833|23.065|14.980|23.999|19.949|
|p17aim 最終版|485.79|409.51|.843|22.944|8.236|23.709|21.022|
|p17confirm 再測定|477.45|399.54|.837|22.944|8.236|23.709|21.022|

p17day、p17unified は共通化前後の中間試作。p17repeat は配光調整前の再測定。最終版は調整前より窓誤差が増えたが、旧版より全領域で改善。単一視点で調整したため他の部屋での一致は未検証。既定は維持。

## [線形パス検証](measurements/classroom-passes.json)

diag は同じ光路からカメラ可視発光・背景、点光源直接光、窓から空に抜けた全反射次数、その他の直接光、残りの間接光を分ける。窓を通る太陽の直接光は「その他の直接光」。診断は最終フレームだけ一括転送し、6面のGPUバッファとステージング各199,065,600 B。個別の表示変換・デノイズ前に加算し、通常の線形出力に対して最終版 RMSE 5.15e−8、最大絶対差1.66e−5。診断用の追加費用は通常版の時間に含めない。

調整前は器具を除いた天井の点光源寄与が平均0.06678、机が0.02178。配光変更で0.02510と0.03097に変化。空の寄与は変わらない。マスクはカメラ可視の発光・背景を除外。Cycles 参照は合成画像のみなので各成分の正解を示すものではない。

サブ研究 [99](https://github.com/lagmajin/rendering-research-sub1/tree/e1d756f/experiments/rendering/99-shared-tree) と [100](https://github.com/lagmajin/rendering-research-sub1/tree/2418c85/experiments/rendering/100-stream-cow) の共有・変更葉更新を確認。全画素の累積が変わるため永続木は保留し、光路の共有と最終一括転送を使用。Issue 更新順先頭は #93 のまま。
