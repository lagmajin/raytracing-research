# DXR Kitchen のWarp停止とNILEの定数化

[探索順とアロケータの追試](ray-order.md)

[2点版](nile-pair.md)の続報。RTX 4070 Ti、621.47、Windows Release、Kitchen 1920×1080、
動的2種512×512。DXRはAgility 722のCLAS、Vulkanは三角形クエリ。2標本、深度指定4。
DXRの球とVulkanの四角形、カメラ標本と直接・間接光標本は別条件なのでAPI内で比較する。

## Nsight Graphics 2026.4.1

[書き出したカウンター](measurements/nile-ngfx.json)。GPU Trace ProfilerでKitchenのseed 42を測定。
RT_CLAS_TRACE_SUBMITS を設定したプロファイル時だけフレーム単位でコマンドを送信。
8 submit後から5 submit、最大500 ms。通常の時間測定はこの環境変数を外し、一括送信に戻した。
Ada set 1のフレーム集計を示す。RT稼働とレジスタ不足によるCS Warp起動停止はピークに対する%、
稼働と各待ちはサイクル当たりのWarp数。各列は異なる指標で合算しない。

|方式|RT稼働 %|レジスタ起動停止 %|稼働|RT結果待ち|L1/TEX結果待ち|命令なし|
|---|---:|---:|---:|---:|---:|---:|
|base|62.00|23.56|9.52|5.70|1.24|0.98|
|nile|69.43|26.69|10.43|6.24|1.27|1.12|
|nilepair|59.40|22.39|9.21|5.57|1.31|0.81|
|nilefast|62.58|23.48|9.49|5.71|1.28|0.89|
|nilelight|57.96|21.72|9.21|5.49|1.34|0.87|

通常NILEのset 2でも稼働9.34、RT待ち5.57。long_scoreboard_pipe_rtcore / active は
各方式で約60%だが、他Warpと重なるため、描画時間の60%を削減できる意味ではない。
RT依存待ちはbaseにも存在し、NILE固有の差を説明しきれない。BVH各段の待ち時間は未分離。
set 0で同期CSキューのレジスタ割当は平均52,264.9、ピーク比79.75%。
Nsightは未対応D3D12インターフェースを警告し、単独ELFは出力されなかった。
スレッド当たりのレジスタ数、スピル、個別SASS命令への帰属は未確認。

## 実験

nilefast は2点版のうち最初の4頂点で光源・散乱別のハッシュ入力を定数にし、
コンパイラが畳み込めるようにした。以後は従来計算。nilelight はこれに間接光の圧縮を加える。
直接成分の最大値 p が1以上なら圧縮しない。0〜1では開始輝度を8から16へ引き上げ、
圧縮強度を 1−p² にする。従来のnileprotectは開始8で固定。いずれも有偏でbeauty専用。
直接光の強さは真の間接ハイライトの保証にはならない。

再現用スクリプトは experiments/renderer-performance 以下。nile_ngfx.py に
1 nile、2 nile、0 nile、1 base nilepair nilefast nilelight を順に渡して標準出力を別々に保存し、
export の後に4つのログを同順で渡す。時間・画質は nile_pair.py fast で別途測定する。
DXRの追加スイッチは --clas-nilefast、--clas-nilelight（固定2 spp）。
Vulkanの追加定義は2点版にRT_NILE_FAST、圧縮時はさらにRT_INDIRECT_TAILとRT_LIGHT_SHOULDER。


## GPU常駐の比較

[生データと選択結果](measurements/nile-fast.json)。各方式の順序をseed 42と87173で反転し、
初めの2回を除くDXR 30回（更新込み）、Vulkan 64回の中央値とP95を各seed別に求めて平均。
MSEは独立seed 743の64標本参照に対する線形RGB。全画素を含む。明部判定は前回と同じく
別の64標本参照も使い、安定して明るい画素から一定の発光面の値を除いた近似。

|API|scene|方式|中央値 ms|P95 ms|MSE|
|---|---|---|---:|---:|---:|
|dxr|kitchen|nile|16.2258|17.4827|0.747610|
|dxr|kitchen|nilepair|16.0955|17.7684|0.747610|
|dxr|kitchen|nilefast|16.4790|17.6411|0.747610|
|dxr|kitchen|nileprotect|16.0548|17.9002|0.732175|
|dxr|kitchen|nilelight|16.6587|18.3927|0.732255|
|dxr|dynamic|nile|1.5091|2.1433|0.028808|
|dxr|dynamic|nilepair|1.3663|1.9888|0.028808|
|dxr|dynamic|nilefast|3.1560|4.5999|0.028808|
|dxr|dynamic|nileprotect|1.3386|1.8711|0.028808|
|dxr|dynamic|nilelight|3.5261|4.3954|0.028808|
|dxr|tiled|nile|1.4446|1.8926|0.027251|
|dxr|tiled|nilepair|1.4157|1.9175|0.027251|
|dxr|tiled|nilefast|1.5122|1.9847|0.027251|
|dxr|tiled|nileprotect|1.3266|1.7917|0.027251|
|dxr|tiled|nilelight|1.3947|2.3187|0.027251|
|vk|kitchen|nile|13.5561|27.8946|0.254914|
|vk|kitchen|nilepair|12.5267|14.4871|0.254914|
|vk|kitchen|nilefast|12.8605|17.3302|0.254914|
|vk|kitchen|nileprotect|12.3871|20.3167|0.165868|
|vk|kitchen|nilelight|12.6002|19.1219|0.174214|
|vk|dynamic|nile|0.3639|0.3682|0.011284|
|vk|dynamic|nilepair|0.3671|0.3733|0.011284|
|vk|dynamic|nilefast|0.3684|0.3734|0.011284|
|vk|dynamic|nileprotect|0.3665|0.3727|0.011284|
|vk|dynamic|nilelight|0.3686|0.3730|0.011284|
|vk|tiled|nile|0.3840|0.3921|0.010128|
|vk|tiled|nilepair|0.3891|0.3965|0.010128|
|vk|tiled|nilefast|0.3898|0.3969|0.010128|
|vk|tiled|nileprotect|0.3879|0.3943|0.010128|
|vk|tiled|nilelight|0.3908|0.3991|0.010128|

- 全シーンの両seedでnilefastはnileと画素一致。既存のNILEプリセットに対し中央値とP95が
  両seedとも下がる条件はなし。DXR dynamicの新規2種は初回4.83、5.69 msに悪化し再現性も低い。
  nilepairはdynamic再試験で中央値平均1.490→1.448 ms、seed 87173のP95は1.831→1.929 ms。
  遅延重視で既定維持。動的2種は圧縮前後で画像一致。
- Kitchenでnileprotectからnilelightへ切替時、安定明部で通常NILEから変化した延べ画素は
  DXR 2830→2818、Vulkan 577→349。圧縮で参照平均を下回った延べ画素は296→292、14→7。
  DXRは速度悪化で保留。VulkanもMSEと中央値が悪化したため、明部優先の試験プリセットのみ採用。
  再実行で同seedの画像は一致したがP95は27.34 ms。遅延の安定化は未達。
- fast の後、同じスクリプトで check-dynamic、fast-report、preview の順に実行。
  sub1先端654c8c0と更新Issueを再確認。未検討分の参照位置は変更していない。
