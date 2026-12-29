# 常駐ワーカーの取得単位とKitchenの遅延

## 42 msの切り分け

[前回の生時間](measurements/room-tile-frames-warp-2048.json)のKitchen第1起動で、暖機込み0始まり42番（暖機後30番、6視点の先頭）が42.172416 ms。前後は5.704704、6.498304 ms。同じ視点の他17件は5.508〜6.569 msで、毎回その視点が重いという説明は合わない。192件の平均6.194 msから最大1件を除く感度分析でも6.006 ms。以下の実測集計では除外しない。

timingStream の隣接する BOTTOM_OF_PIPE タイムスタンプ間で発生。区間内にホストの毎フレーム送信・読み戻し・シーン構築はない。保存時刻直前4分間のSystemログでDisplay、nvlddmkm、WHEAの該当イベントは見つからなかった。過去のGPU実行スケジュールやクロック履歴はなく、プリエンプション、常駐性、クロック、シェーダー内部のいずれに起因するかは特定不能。次の再発時に区別するには同時刻のGPU実行トレースが必要。

## 試作

[前回のwarp](room-tickets.md)と同じ8×4画素、32レーン、2048グループ。両候補で[室内探索上限](room-bounds.md)を常駐版に接続した。全頂点を含む球から一次と間接1回の最大距離を求める。静的、インスタンスなし、正規化方向が前提。有限精度では今回の画像照合の範囲に限る。影線分は変更なし。実際のBVH訪問数は未測定。

- cluster は先頭8巡を固定配分し、残りを動的に配る。32×16画素内の16区画を連続番号にして探索の局所性を狙う。端数のある格子は縦帯に戻す。
- duo は縦帯で隣接2区画を予約し、同一サブグループで順次描く。3840×2160で有効な予約を259,200→129,600回に削減。カウンタは2ずつ進み、最後の奇数区画は範囲検査する。末尾の終了取得は各グループ1回。負荷分散の自由度は下がる。

## 比較

Windows、RTX 4070 Ti、Vulkan Release、静的な室内の横移動6位置、フルHD相当4 spp（3840×2160を2×2縮小）。GPU常駐描画のみ、初期構築・縮小・表示・読み戻しは時間外。基準は両方とも persist 1024。6位置平均の中央値と、32対を起動順反転の2対ずつまとめた時間比の幾何平均の中央値。前回のwarpとの直接対比較ではない。

|室内|方式|基準→候補 ms|短縮率|
|---|---|---:|---:|
|Kitchen|cluster|5.941→6.098|−2.76%|
|Bathroom|cluster|3.882→3.722|4.25%|
|Kitchen|duo|6.064→5.928|1.96%|
|Bathroom|duo|3.753→4.586|−22.29%|

[cluster](measurements/room-tiles-cluster-2048.json) と [duo](measurements/room-tiles-duo-2048.json) は両室とも6位置のHDRが既存の基準とSHA256一致。clusterの計測後にduoを追加した。両方式とも一方の部屋で悪化。探索上限と仕事の配り方を同時に変えたので各要因の寄与は未分離。通常設定への採用は見送り。

## 連続測定

[warp](measurements/room-tile-frames-warp-2048-4runs.json) と [duo](measurements/room-tile-frames-duo-2048-4runs.json) を順に測定。各起動12枚の暖機後に96枚、4起動。起動ごとに最後のHDRを照合。負荷が異なるため方式間の速度比には使わない。

|室内|方式|平均ms|GPU fps|P95 ms|最大ms|5ms以内|
|---|---|---:|---:|---:|---:|---:|
|Kitchen|warp|5.913|169.11|6.600|7.074|0/384|
|Bathroom|warp|3.601|277.68|4.102|4.763|384/384|
|Kitchen|duo|6.215|160.89|7.625|20.178|0/384|
|Bathroom|duo|4.808|207.99|5.472|6.568|282/384|

warpでは42 ms級は再現せず。duoのKitchen第2起動は暖機後の最初の9枚が連続10 ms超で全視点にまたがり、第4起動では別の位置で20.178 ms。重い処理が特定の視点に固定されている証拠は得られなかった。現状はwarpを維持。Kitchenの平均で5 msまでさらに15.4%の短縮が必要。

## サブ研究と再現

[研究126](https://github.com/lagmajin/rendering-research-sub1/tree/00d3cac/experiments/rendering/126-ratio-history) と proof 50、Issue 22 を確認。実測済みの逆順2対を1ブロックとし、基準の現ブロック時間に過去1、3、5ブロックの候補/基準の比の中央値を掛ける。各系列の先頭5ブロック後の計44件で、候補時間の平均絶対誤差は0.0932、0.0765、0.0662 ms。2択の誤りは3、4、2件で、いずれも5%超の損失なし。系列が短く、独立経路や履歴汚染数の保証もない。計時は省略せず全件事後評価した。作業先の最新Issueは#93のまま。

Release の rt_nri_vk_gbuffer_probe、rt_projected_vk をビルドし、ルートから以下を実行。CPU・DXR・Mitsubaは未検証。

```powershell
foreach ($m in 'cluster','duo') {
    python experiments/renderer-performance/room_global.py --tiles $m --workers 2048
}
foreach ($m in 'warp','duo') {
    python experiments/renderer-performance/room_tile_frames.py --mode $m --workers 2048 --runs 4
}
python experiments/renderer-performance/check_room_tickets.py
```
