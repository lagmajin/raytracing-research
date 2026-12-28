# 室内の空間分割と方向別探索

[従来の室内設定](room-bounds.md)。RTX 4070 Ti、621.47、Windows、Vulkan Release。rt_projected_vk と rt_nri_vk_gbuffer_probe を build-hybrid-preview-vulkan で構築。python experiments/renderer-performance/room_spatial.py で候補測定、選択、描画。1920×1080相当4 spp（3840×2160固定格子の2×2平均）、間接1回、横移動6視点。構築・読み戻し・縮小・表示を除く常駐GPU時間。各起動で先頭2対を除き、6視点平均32対の中央値を記録。

--room-spatial N は最長重心軸の中央値で再帰分割。各葉は同様の軸で整列し、1 BLASに最大N三角形。頂点は複製せず構築用索引を12バイト/三角形追加し、既存の隣接情報の上位24ビットで元の三角形へ戻す。静的な非インスタンス入力専用。spatialroom と spatialbins はこの対応表が必須。directionbins と spatialbins は上下2群で二次探索を発行する。レーン内で状態を保持するため、ワークグループ間の再充填はない。SPIR-Vのループ増加を確認したがネイティブ命令の並べ替えは未確認。

[測定値](measurements/room-spatial.json)。列は描画時間ms。方向の有無は同一AS内で対比較した。並べ替えのみと細分割は同一方式を両側で走らせた。ASが違う列は別起動であり、負荷変動を含む。

|部屋|従来→方向別|整列1個|粗分割→方向別|細分割|
|---|---:|---:|---:|---:|
|Kitchen|7.193→7.232|7.358|32個 12.831→12.772|128個 11.460|
|Bathroom|4.854→4.842|4.941|16個 6.493→6.498|64個 7.097|

従来・方向別・単一整列の終端HDRは基準と一致。分割時は終端で不一致。再描画でのフルHD差分はKitchenで165/188画素（粗/細、線形RGB RMSEは共に約0.0000153）、Bathroomで31/33画素（0.05222/0.05241）。同距離の面や境界で探索順が変わる可能性はあるが原因未確定。分割は速度面でも不採用。CPU整列と索引準備はKitchenで231〜292 ms、Bathroomで69〜89 ms。CPU・DXR・Mitsubaは再測定していない。

[サブ研究119](https://github.com/lagmajin/rendering-research-sub1/tree/2c162e5/experiments/rendering/119-adaptive-width)とproof 45、sampling 45、Issue 22を確認。集約後の停止位置は推定せず、起動時のGPU時間を4バッチずつ点検。基準区間が10%超変動すれば従来版を維持。候補の遅い区間とP95も検査し、600フレームに構築費を配賦して2%以上有利な候補だけ残り5視点の一致を確認する。閾値は仮説で、チューニングの試走時間は配賦外。連続稼働中の自動切替や逐次保証はない。今回は両室で従来版を再描画し、終端を照合。候補の残り5視点は未検証。
