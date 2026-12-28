# 室内ベンチマークとCPUのBVH8探索

標準の室内比較を次の2室に更新した。旧[Bedroom](bitterli-bedroom.md)と
[The Grey & White Room](aesthetic/grey-room.md)の手順、結果は引き続き利用できる。

- [Contemporary Bathroom](http://www.blendswap.com/blends/view/75302) はMareck作、[CC0](https://creativecommons.org/publicdomain/zero/1.0/)。855個のOBJと矩形光源1枚。
- [Country Kitchen](http://www.blendswap.com/blends/view/42851) はJay-Artist作、[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)。295個のOBJと矩形光源4枚。

[Benedikt Bitterliの配布ページ](https://benedikt-bitterli.me/resources/)のMitsuba 3版を使用。
アーカイブのSHA-256を照合し、素材とLICENSE.txtはローカルに展開する。素材は同梱しない。
カメラ行列と画角55度、60度を使い、16:9に統一した。Bathroomの原版は正方形。
比較用の変換ではplasticを拡散、導体を鏡面またはGGX、thin glassを通常のガラスに近似。
マスクとバンプのラッパーを外し、下地を使った。色テクスチャは長辺1024以下で線形化。
画質一致の比較対象は同じ変換後のシーンを使う従来のCPU実装。原版との一致は未検証。

```
python tools/interior_pair.py
python tests/primary_quad.py rt_render.exe
python experiments/renderer-performance/interior_bvh.py rt_render.exe --runs 7
```

## 探索方法

- 基準は --single8。単一プリミティブ葉のBVH8で、1本のレイに対し4個の箱をAVX2で一括検査する。
- --bvh-local は2階層を単位に親と直下の内部ノードを連続配置する。再配置中は一時的にもう一組のノード領域を必要とする。葉参照と兄弟順を変えず、構築時間に再配置も含める。
- --primary-quad は同一行の隣接4画素の最初のサンプルをまとめ、共通の節では箱1個に対して4本を倍精度で検査する。各レイで近い順に並べ、距離が等しい場合は元の子番号を優先する。次の節が分かれるか一部が枝刈りされると、残りは各レイの既存カーネルで処理する。端数、2サンプル目以降、二次レイは従来経路。
- 両方とも静止シーン、--single8 が必要。4本束ねる方式はAVX2、標準ピンホール、全画面、透明度マップなし、リンクなし、媒質なしの実験用。乱数列と加算順を維持するため、後続サンプルの乱数を先読みしない。

## 測定

Windows Release、Core i7-13700KF、16ワーカー、16角タイル、1920×1080、
1 spp、seed 42、深度4。シーン読み込みと構築を除いた常駐描画7回の中央値。
方式ごとにプロセスを起動。制御されたクロックやキャッシュミスの計測は行っていない。
[全標本と画像ハッシュ](../experiments/renderer-performance/interior_bvh.csv)。

|シーン|従来 ms|配置のみ ms|パケットのみ ms|併用 ms|
|---|---:|---:|---:|---:|
|Bathroom|568.987|542.332|677.408|610.830|
|Kitchen|542.627|521.946|576.306|544.045|

4方式でPFM全バイト、一次・反射等の継続・影の光線数、箱・プリミティブ検査数が一致。
4本パケットは各室518,400組。箱の検査数を4倍のSIMD組数で割った論理レーン充足率は
Bathroomで98.865%から99.013%、Kitchenで99.360%から99.413%。
ハードウェアの実行効率を表すカウンタではない。既に空きが少なく、振り分けや子の整列の負担が残る。
初期試行ではKitchenの配置のみで9%の悪化も観測した。7回の中央値だけで安定した短縮を保証できない。
両機能とも既定では無効。通常の回帰検査とは別に3、4、17、97画素幅の3 sppを検査した。
全体テスト、Mitsuba比較、CPU以外の速度比較は未実施。

部屋紹介用の画像は別途RTX 4070 TiのDXRで描画した。1920×1080、深度6、
--compact-mesh --no-stats --path-global --path-half --path-neural --path-split、
それぞれ上限64 sppで8回（seed 42, 321, 900, 1977, 7111, 42123, 131313, 240123）。
各回のフィルタ済み線形RGBを平均し、露出倍率1.15、ACESで表示した。

## 葉の局所性と一次レイの自動切り替え

`python experiments/renderer-performance/interior_bvh.py out/ser-config/Release/rt_render.exe --paired --runs 6`
で再現する。[各回の時間とハッシュ](../experiments/renderer-performance/interior_bvh_paired.csv)。
Windows / i7-13700KF / Release / CPU AVX2、16 workers、tile 16、1920×1080、1 spp、seed 42、深度4。
各候補と --single8 --bvh-local を同一プロセスで暖機し、順番を交替して各6回描画した中央値。構築とファイル出力を除く。対照でも確保済みキャッシュの参照だけを止める。

|追加設定|Bathroom 対照→候補 ms|Kitchen 対照→候補 ms|
|---|---:|---:|
|--bvh-hot|584.56→585.78|528.74→529.22|
|--primary-quad|631.00→654.23|529.14→549.46|
|--quad-auto|593.25→625.72|514.54→533.85|
|--bvh-hot --quad-auto|636.23→619.47|530.42→544.02|

hot は静的な面の交差用データを葉の順に複製し、元の材質と法線は最終ヒットで参照する。配列の追加は76.8 / 187.2 MiB。キャッシュミスは未測定。
auto は初回サンプルの横4画素で共有節が8未満、または箱検査のSIMD組数を削減できなければ次の7組を箱側SIMDで処理し、再試行する。518,400組中428,347 / 427,745組で束ねる処理を回避した。
全条件で従来のPFMとバイト一致し、レイ数と箱・形状の検査数も一致した。併用時の時間は2.63%減 / 2.56%増。対照のばらつきも大きく、安定した高速化は確認できないため両方とも任意指定とする。

## 葉データの圧縮

`--single8 --bvh-lean` は静的な葉の原点と2辺を倍精度で保持し、IDと形状を同居させる。外積、内積、行列式は既存の交差式で再計算する。球は元のプリミティブを参照する。--bvh-hot の136 Bから80 Bへ41.18%削減。追加配列は Bathroom 76.77→45.16 MiB、Kitchen 187.19→110.11 MiB。64 Bラインなら16 B境界からの80 Bは2ラインに収まり、従来の面2ラインと別配列のキー1ラインに比べ、面全体を参照する際の範囲が狭まる。実際のキャッシュミスと転送量は未測定。

`python experiments/renderer-performance/interior_bvh.py out/ser-config/Release/rt_render.exe --lean --runs 8`
で[測定値](../experiments/renderer-performance/interior_bvh_lean.csv)を再現する。上記と同じCPU・フルHD条件で各8回交替。--bvh-compare 併用時のみ両配列を確保し、対照は --bvh-hot、パケット設定は両者共通。表は描画中央値と各ペアで圧縮版が速かった回数。配列容量は単独使用時で、比較プロセスの総メモリではない。

|部屋|一次レイ|従来→圧縮 ms|短縮率|速かった回数|
|---|---|---:|---:|---:|
|Bathroom|箱側SIMD|598.63→590.60|1.34%|3/8|
|Bathroom|--quad-auto|706.79→686.74|2.84%|6/8|
|Kitchen|箱側SIMD|660.67→640.79|3.01%|4/8|
|Kitchen|--quad-auto|563.06→544.49|3.30%|6/8|

全条件で既存の基準PFMとバイト一致。対照とレイ数、箱と形状の検査数も一致。時間のばらつきが大きいため速度差は参考値とし、圧縮は任意設定とする。

## 内部ノードの余白削減と兄弟の先読み

CMake の `-DRT_BVH_DENSE_NODES=ON` は CPU Small8 の整列を32 Bから16 Bへ変更する。境界値と子IDはそのまま、末尾の余白を28 Bから12 Bに減らす。区間判定の32 Bロードには非整列対応命令を使う。構造体のサイズが変わるため同一構成で全利用側を再ビルドする。
`--bvh-prefetch` は静的 --single8 の探索で候補が複数あれば、スタック先頭の兄弟の内部ノードか圧縮葉へ先読みを発行する。手前のヒットで枝刈りした場合は無駄になる。既定では両方無効。

前回版 acccae9 と上記 ON の Release 実行ファイルで
`python experiments/renderer-performance/interior_nodes.py previous.exe dense.exe`。
Windows、i7-13700KF、CPU AVX2、16 workers、tile 16、フルHD、1 spp、seed 42、深度4、--single8 --bvh-lean。従来、圧縮、圧縮＋先読みの順と逆順で別プロセスを起動し、各回暖機後4枚、計8枚の描画中央値。構築と保存を除く。[各回の実測](../experiments/renderer-performance/interior_nodes.csv)。

|部屋|内部ノード配列 MiB|従来 ms|圧縮 ms|圧縮＋先読み ms|
|---|---:|---:|---:|---:|
|Bathroom|27.95→26.21|550.64|592.44 (+7.59%)|596.32 (+8.30%)|
|Kitchen|68.98→64.67|535.21|530.49 (−0.88%)|533.75 (−0.27%)|

PFM全バイト、各種レイ数、箱・形状の検査数が一致。配列の使用量は件数×サイズで6.25%減。先読みは圧縮のみより両室で遅く、Kitchenの小差は測定のばらつきに対して小さい。前回版との比較には分岐追加などのコード生成差も含む。キャッシュミス数と転送量は未測定。

## 128 Bの量子化BVH8と履歴による先読み

静的 --single8 用の --bvh-grid8 は各軸の原点と刻みをFP32で保持し、子の境界48個を各8 bitで外側に丸める。積和の融合あり・なし両方で包含を検査し、表現できない範囲では構築を中止する。子IDは整数のまま。構築後に元の配列を解放するので、下表の容量は構築時ピークを含まない。--interval8、--bvh-compare との同時使用は対象外。境界の拡大で探索順が変わるため、同距離の重複面などでの一致は保証しない。

--bvh-history はワーカーごとの4096個のカウンタを子IDのハッシュで引く。スタックに残した次候補のスコアが2以上なら先読みし、候補時に1減算、実際にスタックから探索に移れば2加算する（0〜3に制限）。衝突はヒントの選択にのみ影響する。いずれも既定OFF。

`python experiments/renderer-performance/interior_nodes.py previous.exe current.exe --grid`。前回版90c86f0と今回版の通常構成を上記と同じ条件で比較。CPU i7-13700KF、AVX2、フルHD、1 spp、深度4、16 workers、--bvh-lean、暖機後8回の中央値。[実測CSV](../experiments/renderer-performance/interior_grid.csv)の検査数と先読み件数は最後の出力フレーム。

|部屋|内部ノード MiB|前回 ms|量子化 ms|量子化＋履歴 ms|
|---|---:|---:|---:|---:|
|Bathroom|27.95→13.98|618.35|622.33 (+0.64%)|708.97 (+14.65%)|
|Kitchen|68.98→34.49|545.15|630.35 (+15.63%)|628.01 (+15.20%)|

レイ数と基準PFMは一致。形状検査は浴室で35,954,361→43,780,904、台所で25,917,794→34,610,315に増加。先読み見送りは候補の約8.5% / 12.1%。復号と履歴管理の費用もあり、速度面では採用を見送る。キャッシュミスは未計測。

### 同じシーンのGPU参考値

RTX 4070 Ti、Windows、既存の build-hybrid-preview-dxr と build-hybrid-preview-vulkan の Release 実行ファイルで各3回起動した中央値。CPUの量子化BVHは使わない。DXRは 1 spp、seed 42、深度4、--compact-mesh --no-stats。Vulkanは rt_nri_vk_gbuffer_probe の ray-plane、direct-shadow、--no-visibility --allow-ambiguous-edges --area-samples 1。経路、計測区間、画質が異なり、API間の速度比は求めない。全PFMで有限値を確認。

|部屋|DXR dispatch|DXR 起動〜終了|Vulkan hybrid workload|Vulkan 起動〜終了|
|---|---:|---:|---:|---:|
|Bathroom|7.11 ms|2.70 s|696.30 ms|4.64 s|
|Kitchen|10.00 ms|4.01 s|417.53 ms|10.06 s|

## GPU常駐プレビューとメモリ配置

Windows、RTX 4070 Ti、Release、1920×1080、同じカメラと入力を使った。DXRは --compact-mesh --no-stats、seed 42、深度4、Vulkanは上記の hybrid direct-shadow、面光源ごとに1サンプル。API間で処理が違うため各API内で比較する。

### 操作

```powershell
build-hybrid-preview-dxr/Release/rt_dxr.exe out/interiors/bathroom/bathroom.rt unused.pfm 1 42 4 --compact-mesh --no-stats --present 0
python experiments/renderer-performance/live_view.py dxr build-hybrid-preview-dxr --count 100
python experiments/renderer-performance/live_view.py vulkan build-hybrid-preview-vulkan --count 12
python experiments/renderer-performance/dxr_memory.py build-hybrid-preview-dxr/Release/rt_dxr.exe
```

DXRの --present N はN回の表示要求で終了し、0なら継続。WASDで前後左右、Q/Eで上下、Rでリセット、Escで終了。GPUでReinhardとsRGB変換を行い、フルHDのバックバッファをウィンドウに表示する。PFM保存は行わない。2組のコマンドリストとアロケータを交替し、再利用時だけフェンスを待つ。出力は同じキューで順序を維持する。各更新のRGBA32F全画面読み戻しは33,177,600 Bから0 Bに減る。小さいカウンタと時刻のコピーは残る。

両APIの --interactive は標準入力を使う単一の静的beauty用。--pipeline-setup と --local-scene を有効にして初回構築後に view_ready を返す。1行ごとに view 0.05 0 0 のように元のカメラからのワールド座標差を指定する。view は指定PFMを更新、step は読み戻しまで、trace は画像をGPU上に残し、quit で終了。移動中もASとパイプラインを再利用する。Vulkanの操作はこのコマンド経路のみ。キャッシュ付きGI、積算や複数出力との併用は検証対象外。

### 実測

初期化はデバイス作成と読み込みを重ね、遅延テクスチャを最大4並列で復号。DXRの --pipeline-setup のみを切り替え、通常→並列→並列→通常の各2回の起動から保存・終了までの平均はBathroom 2.36→2.03秒、Kitchen 4.01→3.20秒。純粋な初期化時間ではない。初回PSO生成などの影響は大きく、別ビルドの初回準備に9.08秒かかった例もある。

DXRの --local-scene は静的な形状、材質、測光、ライトのSRVをDEFAULTヒープに転送する。通常と --local-scene --pipeline-setup の比較は各100フレーム×2回の平均。[元データ](../experiments/renderer-performance/dxr_memory.csv)。

|シーン|GPU dispatch ms|読み戻し込み ms|カメラ移動100回の応答 fps|
|---|---:|---:|---:|
|Bathroom|10.23→4.76|13.49→6.98|118.27|
|Kitchen|13.00→4.76|14.92→6.62|118.24|

移動は別実行のstep往復。ウィンドウ表示は含まない。Vulkanの --local-scene は頂点、三角形情報、テクスチャ、材質をDEVICE_LOCALへ転送する。配置だけを変更し順序を反転した2回ずつのGPU workloadはBathroom 717.71 / 654.84→33.35 / 34.60 ms、Kitchen 462.20 / 362.73→121.36 / 123.28 ms。初期転送はworkload外。ホスト可視メモリからの繰り返し読み込みを避けた効果と整合するが、PCIe転送量は未測定。VRAMと初期転送の費用が増える。移動12回のstep往復は27.55 / 18.49 fps。両APIとも移動時に画像が変わり、復帰後は各APIの元PFMとバイト一致した。

|DXR表示要求/秒、各240フレーム|1 spp|2 spp|4 spp|
|---|---:|---:|---:|
|Bathroom|176.50|89.95|70.38|
|Kitchen|59.16|57.75|29.93|

固定視点、初期化を除き最終GPU完了待ちを含む。Present(0,0) の呼び出し速度で、60 Hzの実機では全フレームの表示はできない。ウィンドウ合成や他の負荷で変動する。[表示なしのサンプル数別測定](../experiments/renderer-performance/live_quality.csv)では1・4・16・64 sppで従来のPFMと一致。2 sppは比較用の旧画像なし。プレビュー変換後の画面のバイト一致は検証していない。

参考にしたのは[NVIDIAのVulkanメモリ配置と同期](https://developer.nvidia.com/blog/vulkan-dos-donts/)、[MicrosoftのD3D12同期](https://learn.microsoft.com/en-us/windows/win32/direct3d12/executing-and-synchronizing-command-lists)、[Presentの仕様](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/nf-dxgi-idxgiswapchain-present)。[AilaとLaineの探索効率の分析](https://research.nvidia.com/publication/2009-08_understanding-efficiency-ray-traversal-gpus)も参照し、メモリ帯域だけで速度差を説明せず、API内で測定区間を分けた。
