# Classroom の木材と直接光をパス別に調整する

[前回の分解](classroom-lobes.md)と同じ Windows、RTX 4070 Ti、Vulkan Release、1920×1080、48 spp、最大4バウンス指定。既定は変更せず Classroom のみで選択する。旧 .nodes は再生成が必要。

```
python experiments/renderer-performance/blender_geometry.py main.blend room.rt --cycles-room --cycles-nodes --openings --point-fixtures
python experiments/renderer-performance/classroom_vk.py room.rt tuned.png --standard --gpu-nodes --fixture-mode tuned --paired-day --frames 48 --bounces 4 --resolve cuda
python experiments/renderer-performance/classroom_vk.py room.rt audit.png --standard --gpu-nodes --fixture-mode audit --frames 48 --bounces 4 --resolve box
python experiments/renderer-performance/compare_classroom_passes.py cycles18.exr audit.pfm compare
```

木床と生徒机は元の Mix 比率 2% と 6%、光沢色 0.8 と 1、等方 GGX α=0.1。教師机は光沢なし。抽選と MIS に同じ確率を使う。変換時に失った色は床・教師机・生徒机に 1.35、2.45、1.28 倍の経験的補正を施す。金属系 GGX には球状灯の見かけの半径から幅を加え、一次面の光源別直接光は抽選補正後の RGB 絶対値和を16.5に制限する。元シーンの直接光制限5.5を参考にした近似で、間接光制限や Cycles の全積分器は再現していない。右向きの窓環境光は直接とそれ以降で係数を0.68から0.90と0.35に変更。これらは有偏で他のカメラや照明での妥当性は未確認。

[デノイズ前の線形RGB](measurements/classroom-audit.json)を [旧版](measurements/classroom-lobes.json) と比較。Blender 4.3 OptiX 48 spp 参照。領域別の値は材質マスクではない。

|RMSE|day|tuned|
|---|---:|---:|
|全画面|0.212|0.159|
|鏡面直接光|0.146|0.047|
|生徒机の拡散|0.168|0.086|
|教師机の合成|0.057|0.032|
|床の合成|0.071|0.046|
|窓の直接光|0.245|0.216|
|窓の間接光|0.251|0.200|

窓の直接・間接平均輝度は0.335/0.326から0.409/0.271へ。参照は0.461/0.223。鏡面直接光の最大誤差点の赤は62.78から5.39に低下したが座標は1画素ずれ、まだ強い。Vulkan の再合成 RMSE は5.15e-8。

[常駐計測](measurements/classroom-tuned.json)。初回を除く6組の交互 GPU タイムスタンプ。構築、転送、最終 CUDA OIDN は別。test19 は材質と光の変更で時間比1.057、iso19 は等方化しても1.058。そこで非デルタ経路の継続確率下限を深度1で0.625→0.45、それ以深で0.50→0.35とし、生存時は確率で割る。一次標本数は不変。間接光 RMSE は0.080から0.082へ微増。単一標本列なので分散自体は未測定。

tail19 は旧466.0、新428.8 ms、組ごとの時間比中央値0.946。再測定 final19 は395.6、381.5 ms、比0.9645、MAD 0.0048。最終 OIDN は17.1 ms。CMake再ビルド後の cm19 も時間比0.959、PNGは final19 とバイト一致。表示RGBの64 spp Cycles比 RMSE は旧 p17confirm の22.944から21.676へ。絶対時間の揺れが大きいため別起動間の時間差を効果としない。

[サブ研究101](https://github.com/lagmajin/rendering-research-sub1/tree/4043dc1/experiments/rendering/101-live-pages)、保持区間最適化24、非同期解放27を確認。今回は複数世代の差分ページがなく導入保留。Issue更新順先頭は #93 のまま。
