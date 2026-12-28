# Classroom の照明器具と光源階層

[比較条件](classroom-local.md) は Windows、RTX 4070 Ti、Vulkan Release、1920×1080、4バウンス、Standard、CUDA OIDN。rt_projected_vk と rt_nri_vk_gbuffer_probe をビルドする。

```
python experiments/renderer-performance/blender_geometry.py main.blend lamp.rt --cycles-room --cycles-nodes --openings --fixture-mesh
python experiments/renderer-performance/classroom_vk.py lamp.rt base.png --standard --gpu-nodes --fixed-budget --frames 48 --bounces 4 --resolve cuda
python experiments/renderer-performance/classroom_vk.py lamp.rt tree.png --standard --gpu-nodes --tree-mode tree --paired-fixed --frames 48 --bounces 4 --resolve cuda
```

最後のモードを mask、stream、reuse に変え、出力名を分ける。既定の変換と描画設定は維持。

## 天井灯

旧版は点光源の代用の一辺19 cmの四角形が器具下部に映っていた。room_nodes_2 の camera_hidden で発光材を指定し、一次レイだけ通過させる。NEE・二次光路の発光面は維持。元のシェードのレンダー用細分化を使用し、5000 K の発光色を近似、強度2。点光源の配光や影の可視性はまだ完全一致しない。旧シーンと新シーンの差にはシェードの輝度と三角形数の変更も含む。

## 各方式

- tree は9灯の Classroom 専用。太陽を固定し、残りを廊下と黒板の組、天井3列の計4群に分けた2段木。列の代表位置と広がりで重みを推定してから群内を抽選。全体の25%は一様分布とし、23ビット乱数の離散区間幅で補正する。二次以降に加え、一次の25標本目以降も使用。従来の全灯和と共通の MIS 重みに選択確率の逆数を掛ける。固定48 spp の速度差には一次光源の抽選回数削減も含む。任意配置ではグループ近似で分散が増えうる。
- mask は同じ木で32、40標本時に相対誤差推定5%未満の暗めの画素を停止。残りは最大48 spp。stream は同じ条件で8×8のビットマスクを作り、タイル単位で連続領域を予約、GPU の間接 dispatch で未収束画素だけ処理する。次の判定までリストを再利用。フルHDでバッファ全体66,355,216 B、従来比+33,177,616 B。カメラ移動をまたぐ再利用はしない。
- reuse は stream に加えて16標本の拡散間接照度平均を固定して使用。16標本でプリミティブが変化した画素を除外し、現在と同一プリミティブ、照度差20%以内、安定した拡散面で4回に1回、横隣の照度と現在のアルベドから復元する。直接光は維持。遮蔽境界や稀な高輝度の見落としと相関があり、早期停止と同じく近似。
- サブ研究 [98-multislots](https://github.com/lagmajin/rendering-research-sub1/tree/567d209/experiments/rendering/98-multislots) はGPU転送を含めると出力の大きさで損益が逆転する。今回はリストと照度をGPUに残した。複数の残余網を切り替える最小費用流は単一スナップショットには適用せず。更新順先頭の Issue #93 は変更なし。

## [実測列](measurements/classroom-stream.json)

器具修正後の同一シーンで fixed-budget と候補を交互に先行させ、初回を除く6組の常駐 GPU 時間を比較。構築・転送・最終 OIDN を除く。時間比は各組の比の中央値。別の行の絶対時間は GPU 負荷が違うため直接比較しない。誤差は Cycles 64 spp との表示 RGB RMSE。

|モード|基準 ms|候補 ms|比 ± MAD|全景|机|窓|
|---|---:|---:|---:|---:|---:|---:|
|fixed-budget|—|—|1|26.776|24.677|25.345|
|tree|525.15|475.61|.908 ± .003|26.771|24.616|25.339|
|mask|695.23|619.93|.907 ± .004|26.790|24.620|25.448|
|stream|529.51|497.34|.938 ± .008|26.790|24.620|25.448|
|reuse|523.79|508.84|.964 ± .002|26.790|24.620|25.452|

tree は同一シーンの旧方式との直接差 RMSE 1.017。器具修正前の前回画像から天井 RMSE 16.673→14.520、窓は24.593→25.339に悪化。mask と stream は出力 PFM・PNG ともバイト一致。圧縮や再利用の追加利益は確認できず、キュー生成、局所性、分岐やスナップショットの費用は未分離。固定48標本の tree を推奨する。器具修正前に二次光だけを階層抽選した再利用試作は4.3%低速だったため、一次の後半にも階層抽選を拡張した。
