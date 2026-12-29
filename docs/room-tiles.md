# GPUで室内のタイルを振り分ける

[全画面の二次レイキュー](room-global.md)で発生した状態の往復を避ける。静的な室内プレビューで、一次、影、間接1回を同じレーンで処理する。GPUが毎視点で仕事を振り分け、CPUは分類結果を読まずに後続の実行を記録する。測定対象は横移動するピンホールカメラの6位置。前の画像や交差の再利用はない。

## 実装

- --room-tiles と roomtiles.spv（auto）。32×32の各タイルで対角2点の材質IDを調べる。両方が同じ拡散材質か両方ミスなら1024スレッドの直接処理へ、それ以外は常駐ワーカーへ。前者のグループ数はGPUが書き、vkCmdDispatchIndirectで起動。分類結果はスケジュールだけに使用。画素の積分、サンプル位置、乱数は元と同じ。
- roompersist.spv（persist）。分類用レイを省き、全タイルを常駐ワーカーで処理する対照。1024グループがアトミックなカウンターで8×8区画を取り、空になるまで繰り返す。常駐は1ディスパッチ内に限る。同時に全グループがハードウェアに載ることは仮定しない。
- roomchunk.spv（chunk）。自動分類に8列のストリップ順と4区画ずつの取得を組み合わせる。二つの変更の寄与は未分離。
- 実際の格子は3840×2160で120×68タイル。2リストとヘッダーで261,152バイト。前回の398,131,216バイトから99.93%削減（キューの予約量のみ）。最終時に別途32バイトの検査用ヘッダーを読み、2リストの件数和と、終了確認分を含む取得カウンターを照合する。auto と chunk の追加分類レイは16,320本/視点、一次レイ数の約0.197%。

## 実機測定

Windows、RTX 4070 Ti、ドライバー621.47、Release。build-hybrid-preview-vulkan の rt_projected_vk と rt_nri_vk_gbuffer_probe をビルド。python experiments/renderer-performance/room_global.py --tiles auto を persist、chunk でも実行。基準は openingsfast。フルHD相当4 spp、各視点の分類・描画・同期を含むGPUタイムスタンプ。表示、縮小、構築、読み戻しは含まない。各方式の起動時負荷が異なるので同一起動内の32対で評価。時間は6視点平均の中央値、短縮率は順序反転した2対の比の幾何平均を取った後の中央値。先頭2対のみ除外。P95もここでは6視点平均に対する値。

|部屋|方式|基準→候補 ms|短縮率|P95 ms|5 ms以内|
|---|---|---:|---:|---:|---:|
|Kitchen|auto|5.609→5.368|3.93%|5.667|0/32|
|Kitchen|persist|5.584→4.756|14.88%|4.866|31/32|
|Kitchen|chunk|7.353→6.560|10.68%|6.708|0/32|
|Bathroom|auto|4.492→3.845|14.08%|4.039|32/32|
|Bathroom|persist|4.914→3.773|23.14%|3.846|32/32|
|Bathroom|chunk|5.784→4.951|12.89%|6.429|16/32|

[auto](measurements/room-tiles-auto.json)、[persist](measurements/room-tiles-persist.json)、[chunk](measurements/room-tiles-chunk.json)。auto の6視点で常駐側に回ったタイルはKitchen 3054〜3119、Bathroom 6216〜6353。分類の選択が最適とは限らない。形状の混在度を2点で判定するだけでは、処理費や常駐方式による負荷分散の効果を予測しきれない。

## 個別フレームと選択判断

全3方式、両室6視点、計36枚で保存済みの全追跡基準と縮小前の線形HDRがSHA-256一致。実行統計で直接側は64、常駐側は96レジスタ。レジスタ数だけでは時間順を予測できなかった。[auto 再測定](measurements/room-tiles-auto-repeat.json)では部屋の順を逆にし、Kitchen 7.344→6.527 ms、Bathroom 5.870→5.504 ms。初回とは負荷が異なり、5 ms以内はそれぞれ0/32、12/32。

python experiments/renderer-performance/room_tile_frames.py で persist を2回ずつ独立起動。GPU常駐のまま各位置にタイムスタンプを書き、先頭2周を除く16周を一括取得した。[全フレーム](measurements/room-tile-frames.json)。同じ6位置を繰り返すベンチで、任意の自由移動や表示速度を保証しない。

|室内|平均 ms|平均からのfps|P95 ms|最大 ms|5 ms以内|
|---|---:|---:|---:|---:|---:|
|Kitchen 1|4.830|207.0|5.089|5.221|83/96|
|Kitchen 2|5.319|188.0|8.245|8.500|64/96|
|Bathroom 1|3.851|259.7|4.203|4.523|96/96|
|Bathroom 2|3.927|254.7|4.401|4.559|96/96|

[サブ研究122](https://github.com/lagmajin/rendering-research-sub1/tree/ab1ed6a/experiments/rendering/122-delayed-baseline)とproof 47、[123](https://github.com/lagmajin/rendering-research-sub1/tree/c118310/experiments/rendering/123-audit-tail)とoptimization 47、Issue 22を確認した。最初の速い区間で打ち切らず、再測定を含めた固定件数を集計した。監査の早期選択や誤差上界は移植していない。今回のタイムスタンプだけで突発的な遅延の原因を特定することはできない。

## ワーカー数の比較

python experiments/renderer-performance/room_tile_frames.py --sweep で、同一シーンをGPUに置いたまま、6視点ごとに256、512、1024、2048とその逆順を3回繰り返した。各起動で各設定36視点、2起動。[個別の記録](measurements/room-tile-frames-sweep.json)。平均時間は両起動を同じ重みで集計。画像の読み戻しは通常設定で描く最終視点のみ。各ワーカー数について全画素の同一性は検証していない。

|室内|256|512|1024|2048|
|---|---:|---:|---:|---:|
|Kitchen 平均 ms|9.099|5.277|4.938|5.028|
|Bathroom 平均 ms|5.912|3.921|3.809|3.876|

常駐版の初期値を1024とし、--tile-workers で変更可能。静的な両室の選択候補は persist。自動分類は比較用に残す。通常のレンダラー設定は変えていない。CPU・DXR・Mitsuba、動的な材質・形状は未検証。

[サブ研究124](https://github.com/lagmajin/rendering-research-sub1/tree/958b561/experiments/rendering/124-matched-audit)とproof 48を確認し、比に加え同じ対の時間差を順序別に再集計した。persistの候補先行／基準先行で平均短縮はKitchen 0.860／0.826 ms、Bathroom 1.142／1.110 ms。各室とも32対すべてで短縮。共通負荷が完全に消えたことや別起動での下限は保証しない。
