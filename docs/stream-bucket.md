# 影レイの counting bucket

[比較ソート実験](stream-sort.md)を拡張した。方向または始点の各軸を 2 / 4 / 8 区画に分け、計 8 / 64 / 512 bucket を作る。窓は 256 / 4096 レイ。比較ソートと安定 counting partition は同じ区画キー、同じ同値キーの入力順を使用する。区画数の確保・初期化、キー計算、prefix sum、gather、trace、可視性 scatter を総時間に含める。始点はシーン境界で正規化し、方向は −1～1 を使用。方向・位置の逆スケールは事前計算する。

Windows、Core i5-13600KF、MSVC Release。1 スレッド、Embree 4.5、幅 8 incoherent。8 spp、深さ 6。7 シーン、seed 601/709/811、4 回のランダム順試行。初期確保とレイ収集を除外。準備から復元までは全方式で再利用する作業配列を使用。全方式の可視性を元順 Embree と照合し、同一キーの比較ソートと counting の置換順も照合した。CPU 基準の可視性差は 0。外部負荷は制御していない。

## 結果

速度比は各試行の元順幅8 / bucket 総時間の中央値。下表は 12 通りの bucket から選んだ最大比であり、選択による上振れを含む。

|場面|キー・軸区画数・窓|速度比|
|---|---|---:|
|900 球平面|始点 4 / 4096|0.825|
|756 球 12 層|始点 4 / 4096|1.029|
|Cornell|始点 2 / 256|0.729|
|many_lights|始点 8 / 4096|0.867|
|rough|始点 4 / 256|0.753|
|specular|方向 4 / 4096|0.891|
|triangles|始点 8 / 4096|0.704|

選択後に seed 907/1009/1103/1201/1301、16 回試行で始点 4 / 4096 を独立確認した。時間は ms の全試行中央値。

|場面|元順|比較ソート 準備 / trace / scatter / 総|counting 準備 / trace / scatter / 総|counting 速度比|
|---|---:|---:|---:|---:|
|平面|3.771|4.787 / 3.311 / 0.300 / 8.555|1.430 / 3.291 / 0.240 / 5.102|0.742|
|12 層|5.641|3.218 / 5.349 / 0.275 / 8.977|1.060 / 5.219 / 0.212 / 6.676|0.879|

counting は比較ソートの準備費用を減らしたが、元順に対する総時間の改善は再現しなかった。積分器内で光源 ID を直接使うキューや、並列化した partition は未検証。既定方式には採用しない。

[全場面集計](measurements/stream-bucket-summary.json)・[生データ](measurements/stream-bucket-raw.json.gz)・[独立確認集計](measurements/stream-bucket-confirm-summary.json)・[独立確認生データ](measurements/stream-bucket-confirm-raw.json.gz)。[stream-sort](stream-sort.md) の独立 Release ビルド後、以下を実行する。

```powershell
python tools/bench_stream_bucket.py
python tools/bench_stream_bucket.py --confirm
```
