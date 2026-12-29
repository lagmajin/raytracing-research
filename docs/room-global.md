# 室内1バウンスの全画面キューとWarpの停止

Windows、RTX 4070 Ti、621.47。build-hybrid-preview-vulkan の rt_projected_vk と rt_nri_vk_gbuffer_probe を Release ビルド。前回の [room-live](room-live.md) と同じ静的室内、横移動6視点、間接1回。フルHD 4 spp相当（3840×2160の固定格子を2×2縮小）。全画面の二次レイを対象にし、時間方向の再利用は行わない。

## 計測の分離

- python experiments/renderer-performance/room_global.py で [GPU時間と照合](measurements/room-global.json)。--wide で [大きいワークグループ](measurements/room-wide.json)。基準は openingsfast。GPU常駐時に両方式を連続実行。各値は6視点の平均、先頭2対を除いた32対の中央値。構築、転送、縮小、表示を含まない。速度は別起動間で比較しない。
- 2対ごとに先行順を反転し、時間比の幾何平均を取ってから中央値と四分位点を計算。共通の乗算負荷と一定の順序効果を抑える。[サブ研究121](https://github.com/lagmajin/rendering-research-sub1/tree/ab33c89/experiments/rendering/121-frozen-reference)と proof 46 を参考に、冒頭4対の基準中央値を固定し、以後の2対ごとの基準平均が10%超変動した区間を記録。遅い値も除外しない。急変や方式固有の干渉は補正し切れない。
- python experiments/renderer-performance/room_global_profile.py で Nsight Graphics 2026.4.1、GPU Trace Profiler、Adaセット1とリアルタイムシェーダープロファイラを使用。[独立した各1トレース](measurements/room-global-profile.json)のフレームカウンター。実行時のクロックや計測負荷が異なるため速度算出には使わない。

## 全画面Wavefront

--room-global は同じシェーダーを定数109で一次と二次に特殊化する。一次で直接光を書き、サブグループ単位でキューを予約する。生存レイだけ始点、方向、重み、画素ID、デルタフラグ、移動距離、PDFを格納。GPU生成した間接ディスパッチで二次交差と材質評価を行い、元の画素に加算する。キューが空ならグループ数は0。1画素1経路限定で、追加確保は48×8,294,400＋16＝398,131,216バイト。全件が生存すると書込と読出だけで約796 MB/視点の論理アクセス。実DRAM転送量ではない。

|室内|基準→キュー ms|順序補正後の時間比（四分位範囲）|候補P95 ms|
|---|---:|---:|---:|
|Kitchen|7.116→8.120|1.145（1.139〜1.149）|8.493|
|Bathroom|4.817→5.780|1.206（1.200〜1.215）|5.976|

全12視点で縮小前HDRのSHA-256一致。Vulkan実行統計は一次、二次とも80レジスタ。キューは速度とメモリの両面で不採用。

## 停止理由

ピークに対する割合（%）。フレーム時間の内訳には換算できず、加算もしない。RT結果待ちは long_scoreboard_pipe_rtcore、発行制約は mio_throttle_pipe_rtcore。起動待ちはCSのレジスタ割当によるもの。

|室内・方式|RT実行|RT結果待ち|RT発行制約|L1/TEX結果待ち|起動待ち|DRAM使用率|
|---|---:|---:|---:|---:|---:|---:|
|Kitchen 基準|56.43|12.26|7.87|2.54|17.63|7.49|
|Kitchen キュー|51.32|12.65|7.60|3.51|19.65|27.06|
|Bathroom 基準|51.53|10.11|14.16|3.09|19.28|12.67|
|Bathroom キュー|45.47|10.07|12.84|4.35|19.52|34.48|

KitchenではRT結果への依存、BathroomではRT命令発行の制約がサンプル上の最大の命令発行停止理由。キュー分離で結果待ちはほぼ改善せず、DRAM使用率が増えた。一次・影・二次の各レイ種別への帰属は未検証。

## 64レジスタの試験

--room-wide と roomwide.spv では8×8のタイル16枚を1ワークグループにまとめ、1024スレッドで同じ画素列を処理。幅は128の倍数。両室でレジスタ数は80→64、全12位置の線形HDRが基準と一致。python experiments/renderer-performance/room_global.py --wide --repeat で部屋の測定順を逆にして終端も再照合した。[再測定](measurements/room-wide-repeat.json)。

|部屋|初回 基準→候補 ms|再測定 基準→候補 ms|補正後短縮率 初回 / 再測定|
|---|---:|---:|---:|
|Kitchen|7.118→7.205|5.683→5.591|−0.30% / 1.50%|
|Bathroom|4.394→4.008|4.467→4.134|8.63% / 7.66%|

Kitchenは起動間で基準時間の差が大きい。room_ngfx.py kitchen roomwide --ada-set 1 --compact-ids で取得した[機械語とカウンター](measurements/room-wide-profile.json)では、静的なローカルロード/ストアは0/0から113/88、起動待ちは25.96→23.01%。スピルと整合するが、動的な回数や全命令の原因は断定できない。Bathroomでは選択可能な高速化候補。既定は変えず、CPU・DXR・Mitsubaは再測定していない。

## GPU駆動の範囲

今回の全画面キューではCPUが2段のコマンドを記録し、GPUが生存数と後段の仕事量を決める。段間のCPU読み戻しは不要。フレームの投入、測定、方式選択はホストに残る。生存率が高いとキューの転送が重い。次の仮説は、混在するタイルだけを抽出し、全経路の書き戻しを避けること。未測定。
