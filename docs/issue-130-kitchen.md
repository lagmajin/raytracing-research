# #130 中国語資料の先頭5件とKitchen試験

- [CN-01](https://www.jcad.cn/article/doi/10.3724/SP.J.1089.2023.19490) は光源候補の時空間再利用。既存のRISと#126の光源分布を合わせた場合の再接続後の可視性・PDF検証が未完で保留。
- [CN-02](https://www.jcad.cn/cn/article/pdf/preview/10.3724/SP.J.1089.2022.18837.pdf) の局所平均勾配による再配分をオフラインで部分試験。勾配領域の画像再構成は含まない。
- [CN-03](https://www.jcad.cn/cn/article/2015/12) のMIC上の4ノードSIMD交差はハードウェアBVH内部に適用できない。
- [CN-04](https://www.jcad.cn/cn/article/pdf/preview/10.3724/SP.J.1089.2018.16388.pdf) は動的構築候補。静止Kitchenの常駐描画では再構築しないため未試験。
- [CN-05](https://www.zte.com.cn/content/dam/zte-site/res-www-zte-com-cn/mediares/magazine/publication/com_cn/pdf/2024S1-update.pdf#page=60) の経路分岐による待ちに着目。既存Wavefrontとは別にキュー転送なしで画素の近接性を変える独自案を試した。原論文の分割カーネルの再現ではない。

## 局所勾配

experiments/renderer-performance/gradient130.py で#126修正後のVulkan 320×180、面16・間接16・深度2の3枚を交代で先行標本とした。輝度またはlog1p輝度の上下左右との絶対差平均で上位半数に追加2ブロックを割り当てる。平均2ブロックを維持。均等は先行＋別の1枚の2通りのMSE平均。64×64・64フレーム参照に対する[結果](measurements/kitchen-gradient-130.jsonl)は均等0.023934、線形0.018227、対数0.018216。約24%低下。先行標本の再使用による選択バイアスがあり、面乱数だけが異なる。GPU選別費や独立経路での時間短縮は未確認。

## 画素割り当て

experiments/renderer-performance/lane130.py を専用のReleaseビルドで単独実行。DXRは実験中のみビルド済みpolicyファイルを退避し終了時に復元する。RTX 4070 Ti、Kitchen 1920×1080、4 spp、深度4、静止、transport policy。Vulkanは面4、間接4、MIS、offset-origin。実装間の光輸送条件は異なり各API内で比較。順序01233210、毎起動4回ウォームアップ後32回の常駐trace、別途viewで画像取得。[生データ](measurements/kitchen-lane-130.jsonl)に初期化を含むreadyまでの秒数も記録。数値はGPU msの中央値 / P95 / P99。

|RT_LANE_ORDER|DXR|Vulkan|
|---|---|---|
|未定義|18.542 / 20.611 / 20.868|13.910 / 15.351 / 29.873|
|1 転置|18.231 / 19.867 / 20.414|13.857 / 23.801 / 24.723|
|2 2×2順|18.305 / 20.282 / 20.803|13.992 / 15.055 / 15.228|
|3 蛇行|18.391 / 19.832 / 20.441|13.904 / 14.953 / 15.258|

8×8内でビットを置換する全単射。画素IDから乱数を作る通常の独立経路限定。全16枚がAPI別の基準PFMとSHA256一致。DXR転置は中央値1.68%減だが往路は18.532→18.500、復路18.562→18.185。Vulkan転置のP95は悪化。2起動ずつで裾や負荷変動の分離には不足。既定無効。可変グループ、間接キュー、履歴、VRAM、他シーン、移動時、併用効果は未検証。sub1 0c6e1a75から変更なし。CN-06以降は別試験。

## 勾配適応のGPU試験

experiments/renderer-performance/gradient_gpu130.py --full と同じコマンドに --warm を追加した再試行。専用ビルドを使い出力先は新規ディレクトリ限定。DXRはlane130と同じpolicy退避方式。RTX 4070 Ti、Kitchen 1920×1080、静止、深度4、各パス2 spp（Vulkanは面4、間接2、MIS）、最大16パス、adaptive-error 0.12、compact-active。各APIの通常48パスGPU平均が比較参照。先頭標本を共有し独立の真値ではない。API間の絶対値は比較しない。各系列で参照→012210、2系列の各4回のGPU中央値。毎回別起動でパス間はGPU常駐。[GPU時間・起動を含む経過時間](measurements/gradient-gpu130.jsonl)。warmも別起動でありドライバのキャッシュ状態は未制御。

RT_GRADIENT_BUDGET 未定義は現行の分散ガード。1は既存の最低予算を満たした後、上下左右の平均輝度差を中心輝度（下限0.02）で割り、0.2未満かつ中心分散が低い場合に近傍許容幅を最大35%増す。2は同じ平坦部で中心の分散判定だけを返す。どちらも近似で、ノイズと真の勾配を誤認し得る。専用バッファ追加なし。

|API / 方式|GPU ms|画素パス数|線形RGB MSE|
|---|---:|---:|---:|
|DXR 基準|225.878|32092025|0.01537954|
|DXR 1|228.088|32072560|0.01538197|
|DXR 2|229.018|31922644|0.01538445|
|Vulkan 基準|931.651|29893023|0.05176246|
|Vulkan 1|927.567|29851380|0.05177595|
|Vulkan 2|914.042|29659746|0.05179468|

DXR 2は初回338.749 msも含む。Vulkan 2で中央値1.89%減、MSE約0.062%増。再試行の基準との比較で2.32%の画素が変わり、最大成分差2.839。DXR 2も1.29%の画素が変化。前回の均等配分に対するオフライン改善は既存適応に対して再現せず。各4回では変動と効果を分離しきれないため既定無効。独立seed、動き、別カメラ、VRAM実測、P95/P99は未検証。

## 残り10件の切り分け

以下は独自の縮小実験。原論文全体の追試やDXR/Vulkanへの移植は未完。CPUはCore i7-13700KF、clang++ -std=c++17 -O3 -ffp-contract=off で experiments/renderer-performance/segment130.cpp をビルド。Kitchen small.rt先頭32 OBJ、各先頭最大512三角形、計9460面。8面ごとの頂点から照明付近へ両端を短縮した1190線分。全方式で遮蔽の有無が一致。比較先は総当たりCPU倍精度であり既存のBVHやRTコアに対する速度ではない。[CSV](measurements/segment130.csv) は反復、方式、線分数、面数、通常三角形試験数、箱で省いた数、再利用成功数、探索ms。構築除外、順序固定5回の中央値。その他は experiments/renderer-performance/transport130.py の[独立数値試験](measurements/numeric130.jsonl)。

1. CN-06 [関連する体素可視性](https://mc.spacejournal.cn/cn/article/doi/10.19304/J.ISSN1000-7180.2023.0959)。距離場原著未同定。方式2は線分中点とメッシュAABBの距離が半長を超えるときに除外。実数では三角不等式から成立。二乗差1e-9の余裕は有限精度の証明ではない。方式1の9329098試験から2989802へ、32.523→9.473 ms。箱の重なりに弱い。
2. CN-07 [光学的に厚い媒質](https://www.jcad.cn/article/doi/10.3724/SP.J.1089.2024-00408)。Kitchenに対象媒質なし。光学厚10で2チャネルの同一衝突位置再利用は乱数2→1だが平均の分散0.02261→0.04526。多重散乱とMISは未実装。
3. RU-01 [実効照度の再利用](https://library.keldysh.ru/preprint.asp?id=2018-204)。合成拡散面で反射率を掛ける前の3点平滑化によりMSE 0.00916→0.00356だが照度段差の最大平均偏差0.180。遮蔽境界をまたぐ再利用は保留。
4. RU-02 [Langevin](https://library.keldysh.ru/preprint.asp?id=2023-63)。正規分布でMetropolis補正付き、40000点の100点バッチ法推定ESS毎秒は独立217万、MALA 6.81万。Python実装依存で経路空間は未試験。
5. RU-03 [三戦略の重み](https://library.keldysh.ru/preprint.asp?id=2021-89&lg=r)。離散3提案で独立4096点から逆分散定数係数を学習。別10万組で均等比の分散0.6953→0.4594、平均0.99864（真値1）。BDPTや光子マップの最適重みとは異なる。
6. RU-04 [二階層と光学要素](https://keldysh.ru/papers/2008/prep46/prep2008_46.html)。瞳の対称積分だけの反例。4096→2048点で対称時差0、片側を欠くと絶対差0.418。波長・実レンズは未試験。
7. RU-05 [BVH学位論文候補](https://elib.spbstu.ru/dl/3/2024/vr/vr24-5920.pdf/en/info) は書誌のみで原著採用保留。独自の32面単位の箱（方式5）は方式2より試験を2595422まで減らすが9.780 msに悪化。
8. DE-01 [並列化関連講義](https://vis.uni-koeln.de/fileadmin/sites/VIS/apgk2019/2019-05-16.pdf)。方式4で頂点・辺ベクトルを3配列に分離。方式1の32.523→30.476 ms。SIMD命令、P/E固定は未検証。
9. DE-02 方式0から1へ重心座標uで早期終了、37.009→32.523 ms。原著未同定。共有辺のwatertight保証はない。
10. DE-03 [RTX可視性前計算](https://www.cg.tuwien.ac.at/research/publications/2021/KOCH-2021-GVSDA/)。方式3は直前の遮蔽三角形を必ず再交差させ、外れは方式2へ。383本成功、通常2129872試験に383再検査を追加し6.772 ms。固定線分、前処理未算入。既存影キャッシュを重複移植しない。

sub1 fe1f75ce のHODLR-LU/PCGは今回の分散ガードとは別領域。未精査の履歴を含むためsourcesの位置は維持。
