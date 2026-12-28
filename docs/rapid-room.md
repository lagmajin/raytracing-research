# Kitchen のフレーム時間分布

RTX 4070 Ti、Windows Release、静止カメラ。APIの表示や転送を除くVulkan GPUタイムスタンプ。今回は12回平均を1フレームとせず、1枚ずつ測った。200 FPS の目安は5 ms。中央値の逆数は持続FPSではない。

## 4 spp の比較

roomauto と追加特殊化 roomrapid を同じ投入で AB、BA と交互に64組。先頭4組を除く。3840×2160を2×2平均してフルHD。1間接バウンス、同じ乱数。G-bufferは1 KiB。P95 は昇順57番目。[生データ](measurements/rapid-room.json)

|部屋|従来→試験版の中央値 ms|P95 ms|5 ms以内|HDR最大差|
|---|---:|---:|---:|---:|
|Kitchen|7.644 → 7.326|15.646 → 15.485|0 → 0 / 60|6.85e-5|
|Bathroom|4.412 → 4.326|14.562 → 13.826|52 → 54 / 60|0|

Kitchenでは固定出力で使わない累積処理と動的フラグをSpecId 95で除外した。各組の短縮率の中央値3.72%、45/60組で高速、縮小前の線形RGB MSEは2.99e-15。200 FPSには届いていない。Bathroomは試作で最大差0.492が出たため単灯を対象から外した。単灯での小さな速度差を特殊化の成果と見なさない。Kitchenの1 sppでは最大差0.176が出たため、厳密な一致が必要な場合と1 sppでは roomauto を推奨する。roomrapid は任意の実験シェーダーで、標準動作は変えていない。

## 1・2 spp の追加試験

ネイティブ1920×1080。--film-pair は --ray-only --gpu-mean --resident-frames 2 に限定し、画素中心から対角に±0.25画素ずらす。2本の標本をGPU内で平均し最終結果だけを転送する。標本数が違うので4 sppと同画質の高速化には数えない。[最初の試験](measurements/film-pair.json) ではKitchen 4.328 ms、P95 22.582 ms、50/60枚が5 ms以内。

--timing-stream は短い測定を一つのコマンドバッファに記録し、各出力の完了フェンスとCPU再投入を省く。64枚で64回→1回の投入。個別のGPUタイムスタンプと最後の画像を残す。静止時の処理量を測る用途で、ユーザー入力から表示までの遅延とは別。通常、連続、連続、通常の順で比較し、各64枚中先頭4枚を除く。各組の画像ハッシュを照合した。[再測定](measurements/room-stream.json)

|部屋|spp|投入|中央値 ms|P95 ms|5 ms以内|
|---|---:|---|---:|---:|---:|
|Kitchen|2|通常|4.471|17.844|101/120|
|Kitchen|2|連続|4.493|12.876|94/120|
|Kitchen|1|通常|2.299|8.804|78/120|
|Kitchen|1|連続|2.755|9.349|63/120|
|Bathroom|2|通常|2.156|2.945|120/120|
|Bathroom|2|連続|2.249|2.738|120/120|
|Bathroom|1|通常|1.074|1.378|120/120|
|Bathroom|1|連続|1.071|1.408|120/120|

Kitchenの2 sppは中央値が5 ms以内でも、どちらの投入方式でも遅いフレームが残る。CPU待ちの削減だけでは安定化しない。

サブ研究93・94の残余網の更新は、隣接する証明要求や共通の状態を前提とする。任意の光路間で遮蔽結果を使い回す根拠にはならないため、今回の画質維持経路では使っていない。

## 再現

rt_projected_vk と rt_nri_vk_gbuffer_probe の Release ビルドと [前回の入力](vulkan-room-auto.md) を用意し、リポジトリ直下で実行する。

```powershell
python experiments/renderer-performance/check_resident_room.py
python experiments/renderer-performance/rapid_room.py
python experiments/renderer-performance/film_pair.py
python experiments/renderer-performance/room_stream.py
```
