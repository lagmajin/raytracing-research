# Kitchenと動的シーンの探索順・アロケータ比較

## GPU常駐描画

RTX 4070 Ti、621.47、Windows Release。Kitchen 1920×1080、dynamic と tiled は512角。
[前回](nile-fast.md)同様のAPI別条件で、DXRは球の最終姿勢、Vulkanは四角形の2姿勢を評価した。
seed 42と87173で方式の順序を反転。2標本、深度指定4、各APIの通常版64標本を参照。
初期化・保存を除いたDXR 30フレーム（更新込み）、Vulkan 64フレームの中央値とP95をseed間で平均。
[全測定値](measurements/ray-order.json)。いずれも同一seedのNILE基準と保存時の全画素が一致した。

- raystage は影の可視性を消費する前に独立した放射輝度・MIS計算（DXR三角形）や散乱評価（Vulkan）を置く。
  実際の発行順はコンパイラ依存。遮蔽時にも計算し得る。DXRの球を含む経路は通常の交差処理に戻す。
- raypack は影と間接光の方向を符号3ビットで分類し、Waveの上下半分で生存する相手とのみ交換。
  全体ソートではない。三角形は交差属性を戻した後に元のレーンでシェーディングする。
  DXRは面ID・重心座標等を返し、球混在時は既存のヒット構造を戻す。Vulkanは既存の間接光キューを使い、
  影の端点判定に必要な受光面・光源IDも交換する。キャッシュ更新時は影の交換を避ける。
  いずれも同じディスパッチ内の分離で、中間バッファや追加の全画面パスはない。
- raylocal は既存の幅8グループの縦帯順をNILEと組み合わせ、近傍レイのBVHアクセスを近づける。
  BVHの構築や形状は変更しない。rayboth は3方式を同時に使う。
- DXRは --clas-raystage / --clas-raypack / --clas-raylocal / --clas-rayboth。
  Vulkanは RT_RAY_STAGE、RT_RAY_PACK、RT_ROOM_STRIP=8。標準の不透明三角形クエリ向け。
  experiments/renderer-performance/ray_order.py に dxr、vk、report を順に渡す。

|API|シーン|方式|中央値 ms|P95 ms|MSE|
|---|---|---|---:|---:|---:|
|dxr|kitchen|nile|16.202256|18.162870|0.747610|
|dxr|kitchen|raystage|17.113606|18.421500|0.747610|
|dxr|kitchen|raylocal|16.007431|21.957541|0.747610|
|dxr|kitchen|raypack|16.444656|26.342135|0.747610|
|dxr|kitchen|rayboth|15.878662|17.767757|0.747610|
|dxr|dynamic|nile|1.498621|2.129946|0.028808|
|dxr|dynamic|raystage|3.315455|4.120041|0.028808|
|dxr|dynamic|raylocal|4.224769|5.726849|0.028808|
|dxr|dynamic|raypack|3.747583|4.904577|0.028808|
|dxr|dynamic|rayboth|4.365823|5.629441|0.028808|
|dxr|tiled|nile|1.446397|2.046206|0.027251|
|dxr|tiled|raystage|1.501694|2.082458|0.027251|
|dxr|tiled|raylocal|1.525760|2.361449|0.027251|
|dxr|tiled|raypack|1.459453|2.136014|0.027251|
|dxr|tiled|rayboth|1.460991|2.378447|0.027251|
|vk|kitchen|nilepair|12.347552|13.903506|0.254914|
|vk|kitchen|raystage|12.394528|19.269865|0.254914|
|vk|kitchen|raylocal|12.109312|13.698796|0.254914|
|vk|kitchen|raypack|17.674912|19.362824|0.254914|
|vk|kitchen|rayboth|17.841256|18.995590|0.254914|
|vk|dynamic|nile|0.363336|0.369621|0.011284|
|vk|dynamic|raystage|0.363504|0.368445|0.011284|
|vk|dynamic|raylocal|0.365832|0.371871|0.011284|
|vk|dynamic|raypack|0.587456|0.935698|0.011284|
|vk|dynamic|rayboth|0.579704|0.868000|0.011284|
|vk|tiled|nile|0.382848|0.395807|0.010128|
|vk|tiled|raystage|0.383672|0.391100|0.010128|
|vk|tiled|raylocal|0.386752|0.393030|0.010128|
|vk|tiled|raypack|0.607360|0.925789|0.010128|
|vk|tiled|rayboth|0.600208|0.996749|0.010128|

KitchenでDXR併用は中央値平均が約2.0%減、Vulkan縦帯は約1.9%減。ただし両seedで中央値とP95が
ともに下がる方式はなかった。動的DXR初回の5〜7 ms台は再現せず原因未分離。全て選択式の実験に留める。
Vulkanの交換はKitchenで43%遅い。Wave内で交換してもWave全体の方向集合は不変で、Wave間の集約は行っていない。

[DXRのNsight Graphics測定](measurements/ray-ngfx.json)。前回と同じAda set 1でraystage / raypack / raybothの
稼働Warpは9.04 / 9.14 / 9.55、RT依存待ちは5.22 / 5.53 / 5.51。前回のNILEは10.43と6.24。
set 0の併用版は同期CSレジスタ割当73.61%（前回79.75%）、稼働Warp比18.69%（前回20.25%）。
両方が低下し、稼働Warp当たりの割当減少や個別レイの待ち隠蔽の成功を証明できない。
スレッド単位のレジスタ数・スピルは未取得。プロファイル時間は上の比較から除外。

## Windowsのメモリアロケータ

[3種のC++アロケータと並列読み込みの追試](startup-alloc.md)

[Kitchen実測](measurements/allocator-ab.json)。MSVC Release、共有CRT。RT_TBB_ALLOCATOR=ONで
oneTBBのtbbmalloc_proxyを対象実行ファイルへリンクする。既定OFF。RT_ALLOCATOR_LOG=1で
置換ログを表示。CMake構成を確認し、試験では同じ既存Releaseオブジェクトに追加の
tbb_allocator.cppとvcpkg版oneTBBをリンクした。両APIで置換ログのstatus=0を確認。

experiments/renderer-performance/allocator_ab.py に dxr または vk、標準exe、置換exeの順で渡す。
Vulkanでは先にray_order.py vkで生成したSPIR-Vを使う。CRT/TBBをABBA BAAB順で各4回。
プロセス起動から画像保存・終了まで。DXRは16フレーム、Vulkanは16 traceと1 view。
起動時間にはパイプライン準備、描画や保存も含む。各実行の画像はAPI内で完全一致した。

|区間の中央値 ms|CRT|oneTBB|
|---|---:|---:|
|DXR 読み込み|1312.99|1250.20|
|DXR 形状準備|113.48|112.51|
|DXR 全体|3009.70|2860.56|
|Vulkan readyまで|3578.91|3431.96|
|Vulkan 全体|4623.12|4455.66|

DXRのTBB初回は9698 ms、Vulkanは6386 ms。起動一回だけの用途にはリスクがあり、中央値の差を
そのまま初回の短縮とは扱えない。GPU用VRAMアロケータには変更なし。

--same-name を付けて同一パスに試験用exeを配置するBAAB追試も行った。DXR読み込み中央値は
1242.93→1239.60 ms（約0.27%減）。Vulkanの常駐GPU時間中央値は13.43→13.08 msで、
別名時の20.56→14.71 msの差は再現しなかった。最初のTBB起動の遅延は引き続き大きい。
初回キャッシュ、起動順や他負荷の寄与は未分離。全体既定は変更しない。
本体・sub1の更新Issueと先端654c8c0に変化なし。未検討分の参照位置は維持した。
