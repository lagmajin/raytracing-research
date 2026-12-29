# 全タイルを常駐ワーカーに渡す場合の取得コスト

[前回](room-tiles.md)の persist は全仕事を同じキューへ送る。そこで分類とリスト作成、空の間接起動を除き、カウンタの値から直接座標を得る。幅32ブロックの縦帯ごとに進み、末尾は残り幅で割る。単独使用時のキュー予約は261,152→32バイト（レポート用32バイトは共通、比較時は旧リストも確保）。Dispatchは3→1。実転送量やGPU全体のメモリ使用量の差ではない。

- direct は8×8、共有メモリと2回のバリアで番号を配る。
- warp は8×4、32レーンのサブグループ内で番号を配る。グループ間で仕事を細かく配れる一方、有効な取得回数は129,600→259,200。さらに終了用に各グループ1回取得する。
- 幾何、乱数、シェーダーの画素計算は共通。全画素が同じ処理を必要とする専用の室内プレビューに限る。混在タイルの選別が必要な auto には適用しない。

## Vulkan実測

RTX 4070 Ti、Windows、Release、rt_projected_vk と rt_nri_vk_gbuffer_probe。静的形状、横移動6位置、間接1回、3840×2160を2×2縮小するフルHD相当4 spp。常駐中のGPUタイムスタンプ。分類、同期、描画込み。構築、縮小、表示、読み戻しは含めない。基準は persist 1024。6位置平均を同一起動で32対、時間は中央値、短縮率は逆順の2対ごとに時間比の幾何平均を取り中央値。負荷が異なる起動間の絶対時間を引かない。

|室内|方式・グループ数|基準→候補 ms|短縮率|
|---|---|---:|---:|
|Kitchen|direct 1024|6.123→5.951|2.74%|
|Bathroom|direct 1024|3.821→4.545|−18.28%|
|Kitchen|warp 1024|6.051→6.082|−0.50%|
|Bathroom|warp 1024|3.981→3.655|8.39%|
|Kitchen|warp 2048|6.047→5.847|3.38%|
|Bathroom|warp 2048|4.000→3.664|8.76%|

[direct](measurements/room-tiles-direct.json)、[warp](measurements/room-tiles-warp.json)、[warp 2048](measurements/room-tiles-warp-2048.json)は各6視点で保存済みの基準HDRとSHA256一致。Bathroomの2048では基準負荷の変化が16ブロック中7件。除外せず集計した。

[単独起動](measurements/room-tile-frames-warp-2048.json)で各回12枚の暖機後、96枚×2回を測定。毎フレームの読み戻しはなく、最後の視点を照合。

|室内|平均 ms|GPU fps|P95 ms|最大 ms|5 ms以内|
|---|---:|---:|---:|---:|---:|
|Kitchen|6.194|161.4|6.642|42.172|0/192|
|Bathroom|3.594|278.3|4.054|4.418|192/192|

Kitchenは最大値の原因未特定。2回目だけでも平均5.912 msで200 fps未達。両室とも warp 2048 を次の比較候補に残す。direct はBathroomで悪化。既定は変更しない。CPU、DXR、Mitsuba、異なるサブグループ幅は未検証。

## 再現と時間予測

experiments/renderer-performance/ の以下をリポジトリ直下から python で実行。

- room_global.py --tiles warp --workers 2048 と、--workers を省いた warp、direct。
- room_tile_frames.py --mode warp --workers 2048。別途 --workers 2048 を --sweep に置き換え、[warp](measurements/room-tile-frames-warp-sweep.json) と [direct](measurements/room-tile-frames-direct-sweep.json) で256〜2048を往復。掃引時の画像照合は最後の1024のみ。
- room_ticket_predict.py で[研究125](https://github.com/lagmajin/rendering-research-sub1/tree/101d25d/experiments/rendering/125-heldout-scale)、proof 49、Issue 22の126予告を検討。4方式同時の原実験を2方式に限定し、各逆順ブロックの基準時間は既知として候補を隠す事後検証。90件の平均絶対誤差は前回値0.07480 ms、加算0.08833、倍率0.08825、直近最大3区間の比の中央値0.07326。最後の差は小さく、現在の基準時間も必要。全件への事後適合は予測保証にならず、本番の計測省略には使わない。
