# 移動室内でのBLAS重複と二次レイ再配置

Windows、RTX 4070 Ti、621.47、Release。[室内条件](room-spatial.md)と同じフルHD相当4 spp、横移動6視点、間接1回。rt_projected_vk と rt_nri_vk_gbuffer_probe を構築後、python experiments/renderer-performance/room_live.py を実行。[GPU時間とHDR照合](measurements/room-live.json)。常駐6視点の平均から先頭2バッチと最終出力を除いた32バッチの中央値。表示、縮小、転送、初期化は除外。

## 空間分割

--room-spatial 65536 --room-overlap で各軸の中央値分割を試し、二子の箱の表面積和に共通部分の表面積の2倍を加えた値を最小化。葉の全ペアの重複体積の総和を別実行で測った（多重重複を含む、256葉まで）。両実行の終端ハッシュを照合。

|部屋|BLAS数|体積和 従来→候補|CPU準備 ms|GPU描画 ms|
|---|---:|---:|---:|---:|
|Kitchen|32|1918.57→427.722|198→898|9.628→8.082|
|Bathroom|16|152.843→10.566|100→414|7.719→6.917|

分割方式間は別起動。体積和の減少は探索訪問数の減少を保証しない。両分割とも終端HDRが単一BLASと不一致で残り5位置は未検証。構築と画質を含め不採用。

## 二次探索と常駐時の切替

roomwave は32レーン内の有効マスクとY方向から負方向を前に詰めたレイ列を作る。始点・方向・上限をシャッフルし、交差後にID・距離・重心座標を元のレーンに戻す。異なるサブグループ間の再充填や全画面キューはない。従来版と同じASで順序を入れ替えた32対。両室の全6視点で縮小前HDRが保存基準とSHA-256一致。

|部屋|従来→再配置 ms|対時間比の中央値|再配置P95 ms|
|---|---:|---:|---:|
|Kitchen|5.534→5.690|1.030|5.869|
|Bathroom|5.824→5.872|1.005|5.984|

スクリプトは一致後のみ --room-live-tune を実行。GPU時間の比を係数0.5で平滑化し4対以上で0.98未満なら再配置、1.01超なら従来版に戻す。8バッチごとの再比較と直前から10%超の変動時のリセットを併用。[サブ研究120](https://github.com/lagmajin/rendering-research-sub1/tree/c7ad297/experiments/rendering/120-periodic-cusum)、optimization 46、Issue 22の周期観測の議論を参照。累積検定や誤検出率の保証はない。緩慢な変化は直前値だけでは見逃す。実機では各64バッチ中12回が両方式の監査、52回が従来版。再配置への切替は発生せず。監査の両描画を加えたGPU時間総和を384視点で割るとKitchen 8.839 ms、Bathroom 7.052 ms。別起動で負荷も変わる。監査費用が大きく既定は変更しない。

## Nsight Graphics 2026.4.1

python experiments/renderer-performance/room_ngfx.py kitchen roomwave --compact-ids を両室、openingsfast と roomwave で実行。初回のカウンター取得失敗時に残った[KitchenのELF統計](measurements/room-wave-ngfx.json)ではnvdisasmで6520→6784命令、両方80レジスタ、静的なローカルロード・ストア0。再実行で両室とも[GPU Traceのフレーム統計](measurements/room-wave-counters.json)を取得した。

|部屋|SM使用率%|L2使用率%|DRAM使用率%|L2ヒット率%|
|---|---:|---:|---:|---:|
|Kitchen|24.69→30.98|35.79→43.10|7.24→8.41|98.14→98.23|
|Bathroom|16.34→17.96|38.46→37.96|13.20→13.33|95.94→95.92|

各1トレース、クロック非固定。DRAMの持続帯域飽和を示す値はなく、Kitchenではレーンの入れ替えで命令数が増え、L2ヒット率はほぼ変わらない。RTコア単独の待ち時間や個別命令への因果帰属は未確認。CPU・DXR・Mitsubaは再測定していない。
