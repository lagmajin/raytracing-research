# Junkshop の静止画とキュー選定

## 法線付き粗面ガラスと高画質圧縮

既存のJunkshop native入力から、Cristalの512角マップのみを再生成した。法線はBlenderのNon-Color画像、接線空間、強度0.1。粗さをR、強度を適用して正規化した法線のXYをGBに収める。UVのV反転を考慮して三角形から接線と従法線を復元する。退化UVや視線の裏側を向くときは幾何法線へ戻す。元の接線の頂点補間、個別UV指定、任意のノードには未対応。

両APIの専用ガラスシェーダーではGGX可視法線をサンプルし、偏光2成分の平均フレネル反射率で分岐する。全反射を扱い、透過には放射輝度輸送の屈折率比の二乗を掛ける。分離型Smithモデルで可視法線のPDFと入射側の項を相殺し、出射側の遮蔽項を残す。幾何面の反対側に出る無効標本は寄与ゼロ。レイの開始位置は幾何法線でずらす。単一散乱の近似で、影レイは引き続き直進させる。多重散乱や集光模様を含むCyclesとの等価性は未検証。

- `--studio-glass-normal` で書き出し、`RT_STUDIO_GLASS=1` と `RT_STUDIO_NORMAL=1` で読む。従来のグレースケール粗さにはNORMALを設定しない。マップ形式はシーン全体で統一する。
- `RT_STUDIO_NAS=1` は12 spp向け。合成RGB光路12万組で再学習。入力をシェーダーと同じ直前の平均、変動係数、新しい標本との差、標本数に揃えた。4〜10標本の履歴で残りを予測し、暗部と変動が大きい場所では緩和しない。実画像の誤差上界は保証しない。12以外は元の適応処理。
- `RT_STUDIO_NTC=quality` は元の8ビット格子を保つRGB8（4 B/texel）。学習型16ビットで誤差が大きかったため、品質優先時は等間隔量子化を選択する。DXRは固定機能で補間、Vulkanは4テクセルを復号後に補間。従来の学習型16ビットは `RT_STUDIO_NTC=1`。いずれも0〜1のStudio専用。FP32が既定。

### 再現と評価

下記は新規書き出しの例。実測は既存のUV付きガラスを含むnativeファイルのマップを差し替え、他の入力を固定した。変換にはbpyが必要。

```text
python experiments/renderer-performance/blender_geometry.py main.blend out/fiber.rt --studio --studio-hair --studio-glass-normal
python experiments/renderer-performance/studio_tubes.py out/fiber.rt out/normal.rt --native
python experiments/renderer-performance/studio_neural.py out/normal.rt out/compare --normal --repeats 7
```

Windows Release、RTX 4070 Ti、1920×1080。各設定で起動後に1枚保存し、GPU常駐・読み戻しなしの7回のGPU中央値を計測。適応上限12 spp。表の誤差は各APIで法線あり・非圧縮・上限48 sppを参照した線形RGB RMSE。参照と乱数列を共有する。起動、現像、保存はGPU時間外。短い固定順の試験で外部負荷は制御していない。

|方式|DXR ms|Vulkan ms|DXR RMSE|Vulkan RMSE|
|---|---:|---:|---:|---:|
|粗面屈折、法線なし|386.35|293.47|0.065028|0.064978|
|法線あり基準|388.52|296.24|0.065016|0.064968|
|NAS|388.06|292.68|0.065036|0.064988|
|16ビット|377.11|272.44|0.066223|0.066260|
|高画質圧縮|378.08|284.49|0.065075|0.065020|
|高画質圧縮＋NAS|379.62|493.39|0.065095|0.065040|

同じ12 spp非圧縮とのRMSEは16ビット→高画質でDXR 0.012919→0.002789、Vulkan 0.013266→0.002608。48 spp参照と比較した現像後のRMSE（CPU OIDN、露出−1段、0〜255）は基準→高画質でDXR 5.844→5.850、Vulkan 5.835→5.838。DXRのアトラス要求量は783,089,664→195,887,104 B、Vulkanのテクセルバッファは557,842,448→139,460,624 B。どちらもプロセス全体のVRAMではない。

Vulkan併用の7回は281、297、460、497、496、493、493 msと途中で遅くなった。9回ずつ逆順を含む追試で、併用277.59→高画質279.63→基準295.50→基準293.19→高画質278.75→併用285.42 ms（それぞれ中央値）。遅延は再現せず、原因は未確定。併用は高画質単独に常勝せず、両APIで画質と速さのバランスがよかった高画質単独を候補とする。既定値は変えない。過去の粗面ガラスとNASの記述は当時の実験で、現行設定は本節を優先する。

参照はrendering-research-sub1 #22、246〜249（83d7ea9）まで。双方向環の打切りは残差による検証と失敗時の再求解が必要で、行和0.63で予測を外す例もある。249の下界更新でも室別選択で0.625〜0.627の見逃しがあった。今回の標本列に同じ構造はなく、NASの予測を証明付きの省略として扱わない。作業先更新順先頭は#84。

## 学習による標本配分とテクスチャ圧縮

Windows Release、RTX 4070 Ti、Junkshop 1920×1080、固定カメラ、native毛髪、影透過、ガラス粗さ、間接光フィルタと繊維LUTを共通にした。標本数は適応上限。追加機能は既定で無効。

- `RT_STUDIO_NAS=1` は合成光路12万組で学習した3個のReLUと線形出力を使用する。6標本から12標本に増やしても平均の変化が小さい確率を推定する。GPUでは直前までのRGBの変動係数、新標本と前の平均の差、暗さを入力し、6標本目以降、安定と推定した画素の停止閾値を0.18から最大0.265へ緩める。連続2回の判定は維持。学習はスカラーの6標本平均で、GPUの逐次判定への転用は近似。暗部・外れ値を保護しても不偏性は保証しない。
- `RT_STUDIO_NTC=1` はRGB各チャンネルの線形経路に1個のReLUを足す小型の学習型量子化器。NVIDIA SDKや空間特徴を学習するモデルは使用しない。Junkshopのアトラスのヒストグラムから復号重みを探索し、CPUで逆写像を適用して5/6/5ビットに格納。GPUで4点を復号してから補間する。5ビットのテクセルRMSEは等間隔0.005695→0.005532、6ビットは0.002842→0.002711。8ビットでは等間隔を上回らなかった。学習用アトラスと評価対象は同じ。容量減の主因はビット幅で、学習の効果は等ビット時の誤差低下。色域は0〜1、材質別のレベル0専用。HDR、他シーン、汎用のミップ処理を評価していない。
- `--studio-glass-map` はカメラ用ガラスの画像→線形ColorRampを512角の粗さマップに変換する。元のUVで粗さを引き、二乗をGGXの幅に使って反射・屈折方向を変える。法線マップ、マスキング項や厳密な粗面透過の重みは未対応。試験では既存のnativeデータのCristalを元のBlenderメッシュからUV付きで再出力し、他の材質を固定した。粗さ中央値0.106。全シーンを一括再変換しての確認は未実施。

### 再現手順

リポジトリ直下で実行する。変換はbpy環境を使い、出力先は新しいファイル名にする。既存のRT_STUDIO系の環境変数は外す。単独試験では `RT_STUDIO_GLASS=1` を使用。モデル係数の再計算はstudio_fit.pyで行う。係数は自動で書き換えない。

```text
python experiments/renderer-performance/blender_geometry.py main.blend out/fiber.rt --studio --studio-hair --studio-glass-map
python experiments/renderer-performance/studio_tubes.py out/fiber.rt out/native.rt --native
python experiments/renderer-performance/studio_fit.py out
python experiments/renderer-performance/studio_neural.py out/native.rt out/compare --repeats 9
python tests/studio_service.py
```

### Junkshop の結果

常駐後、保存なしの独立した9要求を基準、併用、圧縮13の順に測定。GPUタイムスタンプの中央値（最小〜最大）、応答は呼び出し側の中央値。別走行で保存した同じAPIの非圧縮48 sppを参照にした。線形RGBはPFM、表示値はCPU OIDNとBlenderの露出−1段で現像した8ビットRGBのRMSE。参照は乱数列を共有する有限標本で、Cyclesの真値ではない。

|API|方式|GPU ms|応答 ms|線形RMSE|表示RMSE|
|---|---|---:|---:|---:|---:|
|DXR|基準12|405.38 (391.45〜408.91)|405.94|0.065003|5.845|
|DXR|NAS＋NTC 12|398.08 (388.70〜411.88)|398.84|0.066111|5.895|
|DXR|NTC 13|426.72 (422.34〜435.78)|427.22|0.063658|5.655|
|Vulkan|基準12|297.99 (294.05〜301.63)|298.92|0.064949|5.835|
|Vulkan|NAS＋NTC 12|274.50 (271.08〜280.90)|276.06|0.066143|5.895|
|Vulkan|NTC 13|304.03 (299.54〜313.83)|305.73|0.063690|5.654|

個別試験（保存あり各5回）のGPU中央値は基準、NAS、NTC、併用の順でDXR 392.78 / 389.24 / 388.77 / 389.98 ms、Vulkan 294.52 / 294.56 / 267.98 / 274.57 ms。NAS単独の線形RMSEは0.065018 / 0.064964、NTC単独は0.066097 / 0.066129。NASの効果は小さく、併用が最速とはいえない。別の保存あり9回ではVulkan併用のGPU中央値272.20 msに対してPFM保存中央値416.64 ms、応答697.08 ms。保存の遅延原因は未確定。起動・現像・保存までの500 msは達成していない。

DXRのアトラス要求量は783,089,664→98,107,392 B、Vulkanのテクセルバッファは557,842,448→69,730,320 B。前者は配列とミップを含む割当情報、後者は論理サイズ。プロセス全体のVRAM使用量ではない。DXR初回に法線用SRVへ圧縮形式を流用してデバイスエラーとなり、法線と環境の形式をFP32に戻して再検証した。

参照更新はrendering-research-sub1 #22、242〜245（389781f）まで。履歴票の比較省略やチェックポイントで局所費用が減っても総時間の優位は未確認。244〜245の観測側からの復元と一方向の閉路合成は構造既知の室間輸送を対象にしており、この任意メッシュの標本配分には未採用。作業先の更新順先頭は#84。今回は経路再接続を併用していない。

## 常駐サービスと差分更新

`experiments/renderer-performance/studio_service.py` は単一シーンを開き、標準入力の各行に対して独立に描画する。例は PowerShell での単一クライアント。通常の単発実行や従来のプレビューは変更しない。

```powershell
'{}','{"light":0,"gain":0.5}','{"material":2,"rgb":[0.8,0.7,0.6],"yaw":0.05}','{}' |
  python experiments/renderer-performance/studio_service.py vulkan out/interiors/studio/native.rt out/beauty.pfm --spp 12
```

DXRは `vulkan` を `dxr` に変更。標準出力の最初のJSONが起動結果、その後は1要求1応答。保存先は同じPFMを上書きするので、必要な画像は次の要求前に退避する。EOFで終了。入力は毎回ロード時からの絶対指定で、省略した上書きは解除する。yaw・pitchはラジアン、offsetはワールド座標の3成分。WFL順の光源1個の倍率（0〜1000）、シーンの材質配列内の非毛髪の拡散材質1個のRGB（各0〜1）を指定できる。番号は0始まり。テクスチャ自体や材質種類は変更しない。

Native毛髪のローカル適応Wavefront用。起動時にシーン、AS、パイプライン、出力を用意して一度描画し、同じプロセスで保持する。カメラ変更でASは更新不要。光源変更ではLight Treeの分布も再構築し、光源列と木だけ転送する。17灯で2,640 B、同じ指定の再送は0 B。材質色は1件12 B。旧指定を解除して別の番号を指定すれば旧番号の復元分も必要。update_bytesはこれらの転送量だけを数える。形状、サンプル数、解像度、テクスチャの変更は再起動。フレーム間の放射輝度履歴は引き継がない。

### RTX 4070 Ti での計測

Windows Release、Junkshop native、1920×1080、適応上限12 spp、ローカル64、間接光フィルタと繊維LUT有効。RT_STUDIO_CACHE / SNAPSHOT / STREAM は同じ既存キャッシュを使用。単発は同じstudio_commandで別プロセスを起動して終了まで各1回。常駐は起動完了後に空の要求を10回送り、各回でPFMを保存。単位はms。計測外で生のPFMを毎回照合した。

|API|単発全体|常駐準備（初回描画込み）|準備中のAS|常駐GPU中央値|コピー中央値|PFM保存中央値|常駐応答中央値|応答最小〜最大|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|DXR|6065.69|4897.96|27.40|388.11|2.00|26.13|417.08|411.45〜431.83|
|Vulkan|9744.43|8535.22|28.00|292.16|2.24|22.68|319.54|312.46〜391.40|

GPU区間はタイムスタンプで、Vulkanのラスタ中央値4.40 msを含む。fence_msは送信から完了までの待機を含み、GPU時間と重なる。total_msはPython側で要求送信から保存完了通知まで。OIDNと表示変換は除外。単発と常駐の差の大半は起動・準備の償却で、レイ追跡カーネルの高速化率には換算できない。外部負荷は固定せず、別の試行ではVulkanの応答が509 msに達した。常時500 ms以内の保証はない。

APIごとに単発と常駐10枚が全バイト一致。光源0の消灯、材質2の黒、yaw 0.05でそれぞれ異なる結果を得た後、初期状態のPFMに一致。`python tests/studio_service.py` では編集済みファイルを独立に起動した結果と差分適用後を照合し、入力エラーからの復帰、同一指定、解除、ガラスと不透明遮蔽物も検証する。

### 中央のメーター

ベンチマーク版のCristalは55,216三角形。元のLight Pathの影・反射判定とTransparent BSDFを含むMixが未対応で、灰色の拡散材質に落ちていた。`blender_geometry.py --studio --studio-glass` はこの構造のカメラ側の屈折率と色を抽出する。Native毛髪の実行時に `RT_STUDIO_GLASS=1` とし、他の特殊化・研究用設定は外す。専用シェーダーの影クエリは**全ガラス材質**を透明扱いする。異なる影設定のガラスが混在するシーンでは使わない。

実験は手元のBlenderファイルのノードから抽出したglass 1 1 1 1.45を既存のnative.rtの該当材質に差し替えた。全アセットの再書き出しは未実施。透過だけでは盤面が暗くなり、影レイも通すと赤い針を確認できた。各3回の常駐応答中央値は透過のみでDXR 428.28 / Vulkan 338.55 ms、影透過込みで425.62 / 328.01 ms。試行数が少なく速度差の有意性は未確認。粗さ・弱い法線マップ、反射レイ用バイパスは未再現。添付の参考画像とは画角・構図も異なる。

### 参照研究と次の検証

rendering-research-sub1 の235〜241（3e34264、Issue #22）を確認。235の選択処理常駐化で局所の費用が減っても全体では差が小さいため、本試験では呼び出し全体も計測した。236〜238の異なる幅のまとめ方と履歴による拒否には損失例がある。239〜241の分割判定の省略は固定の参照条件や履歴が必要で、241の履歴比較30,720→2,869件もGPU全復元込みの有意差は未確認。単一シーンの逐次要求には該当する分割DPがなく、今回は導入しない。作業先の更新順先頭は#84。経路履歴を使う比較は今回の独立描画から分ける。

次はGPU時間の内訳から毛髪交差と適応サンプリングを比較し、保存・応答と次の要求を重ねる場合は出力バッファ寿命を管理する。研究の分割判定、ニューラル推論、シェーダー特殊化は選択費と画質を含めて評価する。Artifact Studio連携の前に複数要求の識別、キャンセル、画像の所有権を決める。

RTX 4070 Ti、Windows Release、1920×1080、深さ4、適応あり。Blender 4.3 の Junkshop main.blend（3,148,725 三角形）から出力。リポジトリのルートで bpy が使える環境から実行する。DXR と Vulkan の Release 実行ファイルと Wavefront シェーダーは事前ビルドする。

```powershell
python experiments/renderer-performance/blender_geometry.py main.blend out/interiors/studio/studio.rt --studio
python experiments/renderer-performance/studio_auto.py dxr out/interiors/studio/studio.rt out/transport/d.pfm --spp 8
python experiments/renderer-performance/studio_auto.py vulkan out/interiors/studio/studio.rt out/transport/v.pfm --spp 8
python experiments/renderer-performance/studio_finish.py main.blend oidnDenoise.exe out/transport/d.pfm out/transport/v.pfm
```

--studio 出力は .wfl とアトラスを伴う専用形式で、両 API の --path-studio と組にする。Principled の画像、2点ランプ＋Mix の一部、発光、粗さ、金属、SSS を512角の各区画に格納。3,093,501三角形に割当。発光の範囲、金属の二値化、UVのにじみと同材質近傍への再交差による肌の近似には限界がある。ランダムウォークや任意のノードグラフの再現は未対応。点7灯は半径ゼロ、面10灯は矩形で直接サンプルし、器具用の仮の発光板は作らない。ノード付き光源は対象外。円形薄レンズ約25 mm、f/0.2、合焦距離8.73。左壁の青い光、顔の照度、前景ぼけはまだ不足。

## キュー別 GPU 時間（ms）

上限8 spp。各方式を順方向と逆方向で測定。DXR gpu_dispatch_ms、Vulkan workload_ms。別プロセスで実行し、起動、構築、保存、CPUデノイズ等は含まない。API間の計時範囲は同一と仮定しない。

|API|局所|全画面|全画面＋一次圧縮|局所48 spp（1回）|
|---|---:|---:|---:|---:|
|DXR|180.67 / 138.79|159.30 / 152.63|214.72 / 152.20|878.01|
|Vulkan|991.65 / 989.14|1104.31 / 1003.51|1142.52 / 1012.79|4586.58|

各方式の最終PFMを局所と照合。DXR一次圧縮だけ線形MSE 1.25e-16、簡易表示最大差1階調。他は差ゼロ。実測ログに選定規則を適用すると双方局所。DXR全画面は順位が逆転した。固定局所に対する高速化は未確認。旧材質との時間比較は光源・交差回数が違うため分離する。

Python 側で初回6枚を描き、局所比で往復とも3%以上短縮し、線形MSE 1e-10以下かつ簡易表示差1以下なら候補にする。中央値で選び画像を再使用。GPU、ドライバ、入力、バイナリ等で24時間キャッシュし --refresh で再測定。初回はシーンも6回読み直し、再利用時もハッシュ費用がある。フレーム内切替ではない。単発は --path-wave --path-adaptive --path-studio で固定が安い。選定・棄却・キャッシュは python tests/studio_auto.py で模擬試験。実機は各方式の個別実行。両APIで tests/path_wave.py 通過。

Cycles OptiX 8 spp の既存参照PNGに対する表示RGB MAE（0–255）。自作側は CPU OIDN 2.5.1 とシーンの色管理を旧版にも適用。旧8 → 新8 → 新48 は DXR、Vulkan とも39.81 → 22.42 → 21.54。参照自体も低標本で、デノイズ差込み。物理的な正しさの証明ではない。

sub1 289f1d8 までの rendering 149–152、proof/sampling 73–76 と Issue 22 を確認。監査更新の共有、打ち切り、次回判定の予約は管理費と残り判定数に依存する。今回の少数の実測候補には合成列の費用仮定を流用せず、予約処理は保留。作業先最新 Issue 84 の経路再利用はこの比較に追加していない。

## 追試：光源選択・間接光・絞り（上記は6035f02の旧仕様）

同じ機材、局所キュー、適応あり、深さ4。再度 --studio で書き出す。旧 .wfl の予約欄が0なら円形絞りと半径ゼロを維持。先頭灯の軸の w に羽根数と回転、各点光源のRGB末尾に半径を格納。実験の入力と再エクスポートした全数値の一致を確認。通常の非studioシーンは対象外。

各拡散・光沢ヒットで17灯を走査。距離、面積、向き、RGB強度から正の重みを作り、逐次抽選した1灯だけ影を調べる。総重み/選択重みを掛けるので、実数と独立乱数の仮定では離散選択の期待値は一様抽選と同じ。有限精度、適応停止、近似した形状や材質まで不偏とは言えない。影本数の上限は変わらず採点費が増える。最初の間接方向と絞りに別々の画素シフト付き準乱数列を使用。6枚絞りの三角形を等面積に抽選。半径付き点光源は受光点向き円盤の投影立体角を抽選し影距離も補正。球形光源との一致は保証しない。

|方式|上限spp|DXR ms|Vulkan ms|表示MAE 補正なし|表示MAE −1 EV|
|---|---:|---:|---:|---:|---:|
|旧版|8|159.73|990.39|22.42|未測定|
|重要度＋6枚絞り|8|201.44|1303.33|23.41|未測定|
|さらに準乱数|8|156.64|1142.23|23.46|未測定|
|さらに準乱数|48|809.14|5474.21|24.89|未測定|
|旧版|48|878.01|4586.58|21.54|未測定|
|準乱数＋有限半径|8|169.24|1429.13|25.81|12.90|
|準乱数＋有限半径|48|1082.26|7690.78|27.88|12.22|

旧8のみ2回平均、他は単発。GPU処理時間のみ。上記 studio_finish.py に --ev -1 を付けた画像は同じPFMを現像し直したもの。既定は補正なし。参照を見て選んだ露出であり、未知シーンの改善や物理精度の証拠には使えない。同露出では全体が悪化。48 spp DXRの左上原点・半開区間で旧→新→新補正のRGB MAEは左壁[0,435)×[0,650)が27.98→9.82→12.35、顔[1135,1310)×[360,530)が27.67→39.24→18.60、前景[1520,1900)×[735,1060)が19.55→26.69→10.72。ぼけ単独の測定ではない。両APIで tests/path_wave.py 通過。

sub1 42d4632、rendering 153–155 と proof/sampling 77–79、Issue 22 の156計画を確認。監査の休止・再開や窓末認証は出力から独立した比較作業のGPU計測。影の評価を省けば画素が変わる本件には直接適用しない。作業先更新順先頭は引き続き #84。

## Light Tree と転送の切り分け（基準 b5bf212）

Windows Release、RTX 4070 Ti、Junkshop 1920×1080、深さ4、局所 Wavefront、適応あり。sppは画素ごとの上限。旧版と同じ .rt/.wfl、CPU OIDN、Filmic、−1 EV。参照は既存の Cycles 8 spp OptiX、0–255の表示RGB MAE。参照のノイズ、デノイザー、材質差も含む。GPU時間は DXR gpu_dispatch_ms、Vulkan workload_ms で、読み込み・初期転送・現像を含まない。単発の差に統計的な保証はない。

- studio_auto.py から両APIの既存 --local-scene を有効化。静的入力をデバイスローカルへ転送するため起動時のコピーと一時的な追加メモリが必要。初版の木と新材質を固定してこのフラグだけを変えた48 sppではDXR 1297.26 → 394.76 ms、Vulkan 6725.47 → 425.01 ms。各API内でPFMのSHA-256が一致。別プロセスのロードと重なった試行を含む参考値。物理的な転送量は未計測。
- 2〜102灯は既存16 KiB内に木を構築。上位3段で最大幅の40%を超える空隙があればそこで分け、ほかは最長軸の中央値で分ける。受光方向、距離、放射量、広がり、葉の向きから兄弟の重みを計算する。枝確率を0.025〜0.975に制限。画素・バウンス別にシフトした基数2の逆根列を子区間に写し直し、経路上の選択確率の積で補正。影レイの上限は変えない。単灯・容量超過・環境変数 RT_STUDIO_LINEAR 設定時は従来の全走査。枝確率の積は有限精度で丸まり、適応停止もある。
- 肌は短距離と長距離の指数分布を1対3で抽選する多重散乱の拡散近似。RGB別の分布で補正し、12 mmを超える場合や同じ表面に戻れない場合は局所評価。境界では近似誤差が残り、内部のランダムウォークは未実装。金属度は二値判定から確率混合へ変更。粗さの二乗をGGXの幅とし下限0.025、直接光と継続光にSchlick反射率を使用。
- 1〜255灯の木の範囲、重複・欠落、容量フォールバックは tests/wave_studio_tree.cpp（C++17、-Iinclude）で検査。tests/studio_auto.py と両APIの tests/path_wave.py も確認。
- sub1 9277712までの rendering 156–157、proof/sampling 80–81、Issue 22 を確認。固定履歴で認証を追加で失った7窓と、負荷変化を含む実運用の区別が必要。今回の分岐は別の積分推定量を生成するので、監査時間の履歴だけでは画質を保証できない。自動的な検証省略は見送り。作業先更新順先頭は #84。

再現例（リポジトリ直下、ビルド済みの両APIと同じシーンを使用）

```powershell
foreach ($api in 'dxr','vulkan') {
  python experiments/renderer-performance/studio_ab.py $api out/interiors/studio/studio.rt out/transport/tree-ab --spp 48 --selectors tree linear
}
```

draw_seconds はプロセス起動、入力、描画、読み戻し、PFMと簡易PNG保存を含む。Blender変換とOIDN現像は別。出力は実行ごとに同名ファイルを上書きする。

### 最終版の実測

金属の多重反射は粗さと平均Fresnelによる幾何級数の近似を追加（係数0.45は経験値）。絞りは対向する同半径の2点を対にし、偶数羽根で標本対の中心を軸上に置く。焦点・絞り径は維持。サブ研究は追加で beb7470（158、proof/sampling 82、#22 の159計画）を確認。単独窓と累積保証の両立を扱うが、今回の単発計測には適用しない。

|API|上限spp|旧GPU ms|新全走査 ms|新Light Tree ms|Treeの別試行 ms|
|---|---:|---:|---:|---:|---:|
|DXR|8|169.24|未測定|64.34|—|
|Vulkan|8|1429.13|未測定|78.24|—|
|DXR|48|1082.26|356.73|352.52|463.23|
|Vulkan|48|7690.78|452.01|412.68|411.70|

同一バイナリ・同一配置・48 spp のTree→全走査の順でDXR 12.33→10.69秒、Vulkan 20.27→18.95秒（draw_seconds）。GPUだけならTreeの短縮はDXR 1.2%、Vulkan 8.7%。特にDXRは別試行との差より小さく、安定した勝利とは言えない。初期化を含む単発処理での優位は確認できなかった。旧版との大きな差の主因は静的入力のGPU配置。前回との時間比をLight Treeの効果として扱わない。

48 sppの全体/左壁/顔/前景MAEは、旧DXR 12.22/12.35/18.60/10.72、新全走査 11.85/10.07/18.74/10.65、新Tree 12.13/11.68/18.25/11.55。VulkanのTreeでは顔18.26、前景11.56。8 sppの全体は12.90→13.73と悪化。前景の金属とぼけの誤差を分離できていない。静止画の全体誤差優先なら全走査も残す。Treeはstudio実験経路に限定。通常のシーンの既定選択は変更しない。

## 交互配置OBJ、毛束、低sppの二候補抽選（基準 cdadd77）

同じWindows Release、RTX 4070 Ti、1920×1080、深さ4、局所Wavefront、適応あり、−1 EV。次のコマンドはプロジェクト直下から実行。変換にはbpy 4.3が必要。

```powershell
python experiments/renderer-performance/blender_geometry.py main.blend out/interiors/studio/hair.rt --studio --studio-hair
foreach ($api in 'dxr','vulkan') {
  foreach ($n in 8,48) {
    python experiments/renderer-performance/studio_ab.py $api out/interiors/studio/hair.rt out/transport/hair-final --selectors tree --spp $n
  }
}
python experiments/renderer-performance/studio_variance.py out/interiors/studio/hair.rt out/transport
```

- 既存OBJ並列経路は192 MiBまでの属性先行・単一材質向け。新経路は1 MiB〜2 GiBの usemtl + 3組のv/vt + 連番面に限定。先に8行ごとの位置を索引化し、最大12スレッドが互いに異なる三角形に直接書く。全頂点と全UVの別配列は作らないが、入力全体と索引を一時保持する。対象外の並びや解析エラーは逐次経路に戻す。両APIで --pipeline-setup を有効にし、画像デコードと初期化を重ねる。VulkanはGPU描画で不要なCPU BVHを省く。
- 髪なし48 sppで旧→新の起動から簡易PNG保存まで DXR 12.33→4.51秒、Vulkan 20.27→8.83秒。前回とのPFM SHA-256一致。髪なし8 sppでも並列OBJ単独で前回のPFMと一致。CPU時間の内訳やキャッシュの温冷は分離していない。
- 実測は前回の変換済み静的形状に同じblendから毛を追加。Faceの親8本と子3200本を各16区間の先細りリボンにした。Blenderの表示用評価済みパスと反射ノードの色を使った拡散近似。透過や異方性、カメラ移動時のリボン回転は未対応。Junkshopには独立の眉毛・産毛を確認できず、別途Curvesの太さと先細り、CLI書き出しを合成シーンで試験。実際の髪は画像で確認した。
- Light Treeは上限8 spp以下で2候補。抽選区間を9/16ずらし、提案確率補正済みの入射光と受光余弦で再抽選。選択確率の逆数と1/2を掛けるので、理想乱数で候補を固定した条件付き平均は二候補の平均。影は最大1本。適応停止や浮動小数点まで不偏とは言えない。環境変数 RT_STUDIO_SINGLE=1 で従来の1候補。

|API|上限spp|毛ありGPU ms|起動〜保存秒|Cycles表示MAE|
|---|---:|---:|---:|---:|
|DXR|8|75.15|5.12|12.663|
|Vulkan|8|93.04|11.07|12.664|
|DXR|48|475.65|5.54|12.066|
|Vulkan|48|674.13|11.81|12.066|

最終版の各条件1回。起動〜保存はBlender変換・OIDN・Filmicを除く。毛ありでのGPU負荷は増加。48 spp顔周辺（x=1065..1389, y=275..589）の表示MAEは旧14.733→DXR13.720、Vulkan13.717。参照自体は8 spp Cycles OptiXであり物理的正解ではない。

毛あり8 sppで1候補→2候補はDXR 73.23→75.15 ms、Vulkan 107.36→93.04 ms。単発なので速度の優劣は保留。DXRはseed 42,305,9001,78で画素別のデノイズ前線形RGBの不偏標本分散を平均し0.0085373→0.0067582（20.8%減）。Vulkanは独立seedで未測定。毛あり48 sppへの線形MSEはDXR 0.009576→0.007909、Vulkan 0.009586→0.007929。共通標本のある比較で、独立参照への誤差とは異なる。

rt_obj_tests、tests/studio_hair.py、tests/studio_auto.py、両APIのtests/path_wave.py通過。sub1 79cab5a の159–160、proof/sampling 83–84、Issue 22を確認。固定履歴での監査解除は共同成功と累積損失が両立せず主判定未達。画素の推定に影響する候補省略には転用しない。作業先の更新順先頭は #84。

## Junkshop strand scattering and persistent acceleration data

Export again with --studio --studio-hair. The 3,208 strand ribbons (16 segments)
use separate Blender reflection and transmission colors, tangent lobes and
two-sided transmission in both Wavefront shaders. This is an approximate
fiber BSDF, without Cycles curve intersections or full internal scattering.
CPU uses a diffuse fallback. The first shared-tint trial increased face MAE
from 13.720 to 13.869, so transmission uses its authored color.

Set RT_STUDIO_CACHE to a **trusted private local directory** or pass
--studio-cache DIR to studio_auto.py. Disabled by default. Never import
third-party native acceleration blobs. Cache sequential OBJ geometry by source
bytes and material mapping, leaving shading, strands and lights live. Cache
compatible driver BLAS separately, rebuilding TLAS. Vulkan uses the single
uncompacted non-spatial triangle path and also avoids redundant studio edge
ownership preprocessing. Allow about 750 MiB for mesh and both BLAS together.
Updating geometry can leave older keys on disk. tests/studio_cache.py covers
truncation, same-size edits and exact restored output on both GPU APIs.

RTX 4070 Ti, 1920x1080, local Wavefront, Light Tree, adaptive caps, depth 4,
seed 42. Example after setting RT_STUDIO_CACHE in PowerShell:

    python experiments/renderer-performance/studio_ab.py dxr out/interiors/studio/fiber.rt out/transport/fiber-repeat --spp 48 --selectors tree tree tree

Repeat with vulkan and 8. Median of three warm separate processes. Wall time
includes startup through PFM and preview, excludes Blender and CPU OIDN.
GPU columns use DXR gpu_dispatch_ms and Vulkan workload_ms respectively.

| API/cap | 739531b single GPU ms / wall s | warm GPU ms (range) | warm wall s |
|---|---|---|---|
| DXR 8 | 75.15 / 5.12 | 74.17 (72.21–83.34) | 4.80 |
| Vulkan 8 | 93.04 / 11.07 | 90.58 (88.75–120.24) | 6.44 |
| DXR 48 | 475.65 / 5.54 | 607.03 (487.51–13084.09) | 5.38 |
| Vulkan 48 | 674.13 / 11.81 | 610.06 (598.17–613.03) | 7.24 |

DXR 48 wall samples 17.969, 5.377, 5.083 s. Stall unexplained.
Same-build 48 single runs disabled / empty cache / restore (s)
DXR 5.38 / 10.93 / 5.38, Vulkan 7.45 / 11.79 / 7.57.
A separate DXR disabled vs warm pair reduced load 2304.84 to 1549.78 ms
and AS build 46.25 to 20.64 ms. Serialization costs dominate first use.
PFM hashes identical per backend across cache modes. No reliable standalone
wall-time or tracing speedup from caching established.

Display RGB MAE (0–255, OIDN Filmic Medium High Contrast EV -1 vs Cycles
OptiX 8 spp EV 0) 48 spp whole frame 12.066 to 12.054 both APIs.
Face [1065,1390)x[275,590) DXR 13.720 to 13.462, Vulkan 13.717 to 13.463.
Hair [1300,1380)x[345,520) 16.571 to 15.806 and 16.579 to 15.817.
Hair remains darker and less curly. This measures display agreement only.

Sub1 through 3d8d219, rendering 161–163 and proof/sampling 85–87,
issue 22 (164 planned), local issue 84 checked. Skipped audit costs cannot
be recovered from survivors alone. Prior count caps did not improve cumulative
certification, so keep all trials including stalls and defer adaptive skipping.

## 円筒候補・シーン復元・長時間停止の切り分け

上記と同じ RTX 4070 Ti、1920×1080、seed 42、深度4、ローカル Wavefront、
適応サンプリング、Light Tree。PowerShell で上の studio_ab.py を実行する前に

    $env:RT_STUDIO_CACHE="$env:LOCALAPPDATA/RaytracingResearch/studio-v1"
    $env:RT_STUDIO_SNAPSHOT=$env:RT_STUDIO_CACHE
    $env:RT_STUDIO_TIMING="1"

最後の変数は DXR の単発描画で使用。標準出力を保存し、
python experiments/renderer-performance/studio_stalls.py ログ名 で 100 ms 以上の連続区間を集計。
各サンプルのタイムスタンプには GPU の割込みや実行待ちも入り得る。末尾の適応処理は
総 GPU 時間にのみ含む。計測版の中間試行で 8506.08 ms を再現し、サンプル9〜30の
合計は8199.08 ms、残り18サンプルは各約8 ms。フェンス待ち8544.93 ms、
GetThreadTimes 差分15.625 ms、AS 22.85 ms。同一出力の別試行では同区間169.08 ms。
前回の13084.09 msそのものにはサンプル別記録がなく、同じ原因かは不明。
CPUの待機中の計算量では説明できない。常駐ページの退避、外部負荷、ドライバの
どれが原因かを特定できる同時トレースはない。サブ研究164〜166、proof/sampling 88〜90、
sub1 #22 と本体 #84 を確認。CPU時計は粗く、差分0を無処理の証拠にしない。

BLAS は GPU のサイズ照会と読み戻し後に専用バッファへ複製し、検査値計算と
ディスク書き込みを非同期化。一度に1件、終了時に完了を待つ。GPU 側の同期は残る。
シーン復元は別指定。対応する Blender 出力のカメラ、環境、材質、形状、毛髪、
画像とミップを保存し、レンズと Light Tree は別のバイナリで保持。原画像は第0段から
復元。未対応命令や容量超過時は従来経路。信頼済みローカル専用、ABI依存。
新規スナップショットは1,808,917,152バイト（ヘッダ除外）。原本を照合するため
元ファイルは必要。破損・同サイズ編集・両APIの復元は tests/studio_cache.py で確認。

毛髪は三角形リボンにヒットした位置から短辺を直径とする局所円筒の側面を
二次方程式で解く。退化や端の不確実な場合は従来法。可視性、影、交差順、光線の
再出発位置はリボンのまま。独立した曲線プリミティブではない。内部反射は色ごとの
減衰と反射率の積を公比とする幾何級数で近似。初版でDXR右髪MAEが15.806から
15.880に悪化したため、円筒法線をフィルタし透過色の一部を反射側にも戻した。

最終版の独立プロセス3回の中央値。総時間の範囲は上と同じ。BLASは全行復元。
各APIで48 sppのシーン復元有無はPFM SHA256一致。別々の時間帯のため負荷差あり。

| API | 上限 | シーン復元 | GPU ms | 総秒 |
|---|---:|---|---:|---:|
| DXR | 8 | 有 | 92.25 | 6.56 |
| Vulkan | 8 | 有 | 113.77 | 7.71 |
| DXR | 48 | 無 | 503.96 | 5.36 |
| DXR | 48 | 有 | 553.85 | 6.91 |
| Vulkan | 48 | 無 | 454.40 | 6.39 |
| Vulkan | 48 | 有 | 479.19 | 8.20 |

DXRの48 sppシーン読み込み中央値2014→3685 ms。大きな展開済み配列の読み込みと
原本・ペイロードの照合が加わり、従来の並列画像デコードと準備の重なりも失う。
全シーン復元は既定無効。BLAS書き込みの単独短縮量は未測定。
48 sppの表示MAEは全体12.054→12.052、顔DXR 13.462→13.413、
Vulkan 13.463→13.413、右髪DXR 15.806→15.670、Vulkan 15.817→15.691。
同じ参照を調整に使用しており、独立検証ではない。髪の暗さとシルエット差は残る。

追補：sub1 167、proof/sampling 91 の同期方式比較も確認。壁・CPU同時改善は4試行中1回、
最長窓対を除くと逆転。DXRは既にイベント待機であり、CUDAでの集計値を転用しない。

## WDDM予算・マップ復元と毛髪側面の交差実験

RTX 4070 Ti、Release、Junkshop 1920×1080、48 spp上限、深度4、seed 42、ローカル
Wavefront、適応サンプリング、Light Tree。上の変数と同じ条件。プロセスを毎回起動。
RT_STUDIO_TIMING 設定時のみ、DXR送信前、待機中約250 msごと、終了時にアダプタの
QueryVideoMemoryInfo を記録。studio_stalls.py で最小予算余裕と非ローカル使用幅を集計。

* 41,192.03 ms の GPU 区間で、フェンス待ち45,851.4 ms、スレッドCPU差分0 ms。
  送信前後と待機中177回の計179点すべてで、ローカル1,739,870,208 B、
  予算11,771,314,176 B、非ローカル1,415,127,040 B。別の15,737.17 msの試行も
  83点で同値。長時間待機中のWindows GPU Engineカウンタでは別プロセスの
  3Dエンジン占有がほぼ100%。負荷競合が有力。過去の停止の原因、個々の退避や
  スケジューラの停止は未確定。予算はイベント履歴ではない。Vulkanの復元試験でも
  mapped、buffered各1回がフェンスのタイムアウトで失敗し、各1回成功。
* RT_STUDIO_SNAPSHOT はv2に変更。Windowsでは読み取り専用マップ、他OSまたは
  RT_STUDIO_BUFFERED=1では通常読み込み。頂点は倍精度のまま、画像・全ミップの
  RGBだけFP32。平均値の丸めはありうる。スナップショット本体1,808,917,152 →
  1,255,269,156 B（30.6%削減）。DXRの初回生成5544 ms、マップ復元2442 ms、
  通常復元3421/2769 ms、全体復元なし1611/1659 ms。原本照合、検査値とCPU用
  配列への展開は残る。今回の成功した各API内でキャッシュ比較のPFMハッシュ一致。
  一部の試行中に他のGPU負荷があり、方式別のGPU性能差とは解釈できない。

### 毛髪を試す

    python experiments/renderer-performance/studio_tubes.py out/interiors/studio/fiber.rt out/interiors/studio/tube.rt
    $env:RT_STUDIO_TUBES="1"
    python experiments/renderer-performance/studio_ab.py dxr out/interiors/studio/tube.rt out/transport/tubes --spp 48 --selectors tree

vulkan も同じ。通常リボンへ戻す前に $env:RT_STUDIO_TUBES=$null とする。
専用エクスポートの三角形の順序と直角の頂点を維持すること。通常の毛髪には使用不可。
四角柱側面からインラインシェーダーが有限円筒の交点と法線を求め、最寄りの解析解まで
再探索する。影レイにも適用。三角形数3,248,173→3,559,349。ネイティブの手続き型
AABBヒットグループではない。端面・関節の隙間、内部始点、軸方向、極端な密集時に
最大32候補で打ち切ることによる見逃しあり。tests/studio_tubes.py の斜視幅は
両APIで四角柱40px→円筒28px。tests/studio_cache.py の破損・同長編集・復元も通過。

屈折率1.55、Schlick反射率 F、直径透過率を屈折角に応じた弦長で補正した T とし、
透過は (1-F)^2 T / (1-(FT)^2)、反射側への内部戻りはその FT 倍。
色素散乱と分ける比率、角度ローブは近似。繊維間の完全な輸送解ではない。
研究168とproof/sampling 92、sub1 #22 の169計画、本体 #84を確認。初版の
リボン→円筒→円筒→リボンのGPU msはDXR 416/671/670/425、Vulkan 595/1092/1054/620。
外部負荷の影響が残り、初版の右髪MAEもDXR 15.670→16.752に悪化した。

最終版は両側に同じ透過係数を使い透明経路の配分を30%に固定。以下は各1回の再測定。
総秒は起動からPFM・プレビューまで。比較は上と同じOIDNと表示設定、Cycles 8 spp基準。

| API | 形状 | GPU ms | 総秒 | 全体MAE | 顔 | 右髪 |
|---|---|---:|---:|---:|---:|---:|
| DXR | リボン | 408.08 | 5.64 | 12.052 | 13.416 | 15.672 |
| DXR | 円筒 | 670.52 | 6.20 | 12.065 | 13.746 | 16.597 |
| Vulkan | リボン | 535.87 | 8.36 | 12.052 | 13.413 | 15.691 |
| Vulkan | 円筒 | 770.40 | 7.54 | 12.065 | 13.739 | 16.603 |

円筒で暗くなる傾向とGPU時間の悪化が残るので既定化しない。Vulkan総秒の逆転を
高速化とは判定しない。DXRの通常経路も再コンパイル後は前回とPFMハッシュが違い、
表示誤差は近いがビット一致はしない。キャッシュ間の一致とは別の比較。

## ネイティブ毛髪AABB・負荷による開始待ち・転送用キャッシュ

RTX 4070 Ti、Release、Junkshop、1920×1080、上限48 spp、seed 42、深度4、
Wavefront local / Light Tree / adaptive。総時間は新規プロセス、負荷確認と開始待ち、
PFMとプレビュー保存まで。BlenderとCPU OIDNは別。信頼できるローカル専用。

    python experiments/renderer-performance/studio_tubes.py out/interiors/studio/fiber.rt out/interiors/studio/native.rt --native
    $env:RT_STUDIO_CACHE="$env:LOCALAPPDATA/RaytracingResearch/studio-v1"
    $env:RT_STUDIO_SNAPSHOT=$env:RT_STUDIO_CACHE
    $env:RT_STUDIO_STREAM=$env:RT_STUDIO_CACHE
    $env:RT_STUDIO_TIMING="1"
    $env:RT_STUDIO_NATIVE="1"
    $env:RT_STUDIO_SCHEDULE="1"
    python experiments/renderer-performance/studio_ab.py dxr out/interiors/studio/native.rt out/transport/test --spp 48 --selectors tree tree

vulkanも同様。RT_STUDIO_NATIVEは専用出力に限定。毛髪を末尾にまとめ、各区間の
始点、半径方向、軸を直角三角形の形式で格納。通常リボンと旧四角柱では解除する。
DXRはcompact triangle、Vulkanは位置込みのフラットなメタデータで実行。
51,328区間を410,624三角形から51,328箱に変更。静的三角形BLASと分離し
後者だけをシリアライズ。インラインRayQueryのAABB候補で有限円筒側面を解き、
DXRでCommitProceduralPrimitiveHit、VulkanでrayQueryGenerateIntersectionEXT。
最近接探索の32回上限は不要。端面・関節、内部始点、テーパーは近似のまま。
斜視テストで四角柱40px、旧円筒とネイティブは両APIとも28px。

透過エネルギーのうち次の繊維に入る係数を e=0.65 T とし、反射色 c で
c e / (1-e(1-c)) を幾何級数で加算。繊維間の個別の位置を追うモデルではない。
影レイは各交点で直径透過率×0.909を乗算。屈折による方向変化と弦長差を無視。
旧円筒、AABB初版（不透明影）、透過影版の順に右髪の表示MAEは
DXR 16.597 / 17.277 / 15.440、Vulkan 16.603 / 17.321 / 15.471。
露出と領域は上記と共通。最終版の全体MAEは両方12.054、顔は13.392 / 13.389。
暗さは残る。透過影により遮蔽物一つで打ち切れる条件が減った。

studio_auto.draw の開始前に単一NVIDIA GPUで使用率80%以上なら最大約8秒の
バックオフ。取得失敗・複数GPU時は即実行。動作中のプリエンプションは行わない。
sub1 169〜170、proof/sampling 93〜94、#22の171計画、本体 #84を確認。
時変負荷が結果を反転し得るため、旧→新→新→旧の全試行を記す。同期時間だけで
他負荷分を差し引かない。単体テストでは負荷低下と待ち上限の両方を確認。

| API | 旧円筒→native→native→旧円筒 GPU ms | 同じ順序の総秒 |
|---|---|---|
| DXR | 3430 / 1663 / 1620 / 839 | 34.03 / 7.30 / 7.17 / 6.50 |
| Vulkan | 1074 / 1807 / 1806 / 1087 | 11.39 / 10.79 / 8.98 / 10.52 |

各方式2回のPFMはAPI内で一致。DXR先頭は負荷確認時26%でも長時間化し、
起動前の観測だけでは防げない。Vulkan新方式の初回は静的BLAS保存あり。
今回の機能は既定無効。GPU速度の改善は確認できない。

RT_STUDIO_STREAM はGPU形式の面データ（DXR 345605724 B、Vulkan 307205088 B）
を別ファイル化。Windowsで検査済みマップから4 MiBずつGPUのホスト可視転送領域に
ワーカースレッドで直接コピーし、他の準備と重ねる。ローカルVRAMへは従来の
コピーコマンドを使用。DirectStorage、描画中のページ入替、全資産のゼロコピーは
未実装。キー照合のためCPU側のパックは残る。

転送用キャッシュ無効の追加2試行はDXR 7.81 / 6.84秒、Vulkan 9.24 / 9.04秒。
両APIで有効時とPFM一致。別時間帯であり小差から高速化を主張しない。

## 透過影・散乱テーブル・実行中の投入量調整

上のネイティブ版と同じRTX 4070 Ti、1920×1080、48 spp上限、seed 42、深度4、
Wavefront local、Light Tree、適応サンプリングを使用。下記は追加の実験設定。
RT_STUDIO_NATIVE と RT_STUDIO_STREAM は有効のまま、指定解除には環境変数を削除する。

* RT_STUDIO_LUT=1 は毛髪材質がすべて同一の無彩色透過率で、Light Treeの末尾
  4 KiBが空いている場合のみ有効。視線余弦を256点に分け、F、T、FT、多重透過の
  級数和をfloat4に格納して線形補間。各シャドウ候補での材質読み出しを共通係数に
  置き換える。着色や混在時は従来式。候補棄却用の透過率しきい値は導入していない。
* RT_STUDIO_TIGHT=1 は毛髪BLASの各軸に円盤の射影半径を使う。正規化軸 t に対し
  r√(1−t_k²) に丸め余白を追加。元のOBJで余白を除く倍精度試算では51,328区間の
  箱表面積の合計1180.94→1166.02（約1.26%減）。実際のBVH内部ノード面積や
  候補数ではない。実数での包含とハードウェア交差結果の一致は区別する。
* RT_STUDIO_PACE=1 で単発ローカルWavefrontを2サンプルずつ投入し、フェンス待ちを
  含む完了時間が100 ms超なら半減、40 ms未満なら倍増（1〜16）。画像の読み戻しは
  最後だけ。中間同期のためGPU時刻差にホストの再投入待ちも含む。サンプルの途中で
  割り込めない。起動前の RT_STUDIO_SCHEDULE と独立。
* RT_STUDIO_DSTORAGE=1 はWindowsでMicrosoft.Direct3D.DirectStorageのNuGet 1.3.0を
  展開し、CMakeに -DRT_DSTORAGE_ROOT=<展開先> を指定したビルドで検証。
  既存のローカルキャッシュの検査後、DirectStorageファイルキューから16 MiB単位で
  ホスト可視の転送領域へ読み込む。失敗時はマップコピーへ戻す。studio_stream の
  directstorage を確認する。GPU解凍やファイルから専用VRAMへの直接書込みは未実装。
  原本からのパックと検査値照合が残り、ファイルを二度読む費用もある。

サブ研究171・172とproof/sampling 95・96、sub1 #22 の173計画、本体#84を確認。
171の双対乗数評価286080→1260回、172の複数許容率の境界共有による保存ログ上の
94%減は比較判定の費用であり、描画自体の短縮率に転用しない。負荷の偏りがあるため
両端の基準を含む生測定を残す。順序は基準、全機能、箱のみ、LUTのみ、全機能、基準。
GPU区間とプロセス総秒を分ける。検証時の起動前スケジューラは全行で有効。
ビルド例（パッケージは同梱しない）と全機能での実行例：

    cmake -S . -B build-hybrid-preview-dxr -DRT_DSTORAGE_ROOT=C:/deps/ds130
    cmake --build build-hybrid-preview-dxr --config Release --target rt_dxr
    $env:RT_STUDIO_TIGHT="1"
    $env:RT_STUDIO_LUT="1"
    $env:RT_STUDIO_DSTORAGE="1"
    $env:RT_STUDIO_PACE="1"
    python experiments/renderer-performance/studio_ab.py dxr out/interiors/studio/native.rt out/transport/opt2 --spp 48 --selectors tree

Vulkanでは既存のbuild-hybrid-preview-vulkanとrt_nri_vk_gbuffer_probeを使用。

### 外部負荷下での切り分け

初期試験では広い箱にも座標依存の余白を追加した。この条件の再現には
RT_STUDIO_PADDED=1 を設定する。現行既定は前版と同じ余白。表は同じビルドで
全条件を実行した順番。時刻差はms、括弧内は起動前の待ちを含む総秒。

| 試行 | DXR | Vulkan |
|---|---:|---:|
| 広い箱 | 27408 (41.64) | timeout、再試行1284 (6.63) |
| 全機能 | 1690 (6.33) | 1792 (12.85) |
| 射影箱のみ | 1141 (6.30) | timeout、再試行1267 (6.71) |
| LUTのみ | 1303 (6.68) | 1286 (8.54) |
| 全機能 | 1791 (7.39) | 1306 (6.83) |
| 広い箱 | 39752 (45.88) | 1308 (7.33) |

DXRの両端で別プロセスの高負荷があり、時間比を短縮率とは扱わない。
DXR追加試験（広い箱、LUT、LUT、広い箱）は1234、1235、1241、1119 ms。
全機能で再実行時のPFMは両APIとも各々一致。基準に対する線形RGB RMSEは
DXR / Vulkan の順で、LUTのみ 3.0e-8 / 2.6e-8、全機能 0.001895 / 0.001882。
射影箱のみでも全機能とほぼ同じ差が出た。表示RGBの最大差はLUTのみ1階調、
全機能40 / 43階調。全機能のCycles右髪MAEは15.397 / 15.414で全体的な
暗さは悪化していないが、局所差を許容できない場合には射影箱を使わない。
同一露出の表示比較であり、物理精度保証ではない。追加のフェンスと転送方式を
合わせた総時間にも一貫した短縮がなく、機能は独立した試験オプションとした。

### 前版の箱に戻した最終確認

RT_STUDIO_TIGHT と RT_STUDIO_PADDED を両方解除。各条件1回、GPU ms（総秒）。
両APIの転送用キャッシュはヒット。基準は今回のReleaseで追加機能をオフにしたもの。

| API | 基準 | LUT | LUT + DirectStorage + 投入調整 |
|---|---:|---:|---:|
| DXR | 1144.43 (5.60) | 1169.20 (5.54) | 1592.22 (6.09) |
| Vulkan | 1150.21 (7.67) | 1183.48 (7.16) | 1179.71 (7.11) |

後二列のPFMはAPIごとに完全一致。前コミットの透過影版に対するLUTの線形RGB
RMSEは約3.0e-8 / 2.6e-8、OIDN後の表示最大差は各1階調。右髪のCycles表示MAEは
DXR 15.43983→15.43986、Vulkan 15.47102→15.47102。今回の基準自体も再コンパイルに
よる微差あり（前版との差の最大値は線形で約1.2e-7 / 6e-8）。同じ比較で射影箱を
含む全機能は表示最大差40階調。GPU時間の短縮は最終試験で確認できず、特にDXRで
投入調整の同期コストが重い。tests/studio_tubes.py で色付きの解析式への復帰と
無彩色LUTの誤差、tests/studio_auto.py と tests/studio_cache.py で既存経路を確認。

## Junkshop 500 ms 実験

RTX 4070 Ti、Release、native.rt、1920×1080、seed 42、深度4、Light Tree、
適応spp上限、毛髪LUT有効。studio_ab.py の tree 単発、シーン・BLASキャッシュあり。
各API内で通常48の線形PFMを参照。真値やCyclesとの誤差ではない。
GPU時間はdispatch全体で起動、ファイル、CPU OIDN、Filmic EV−1を除外。
通常48の初回計測と、別走の画素別計数の合計は次の通り。

|API|交差 ms|材質 ms|影 ms|一次|二次とSSS|影|
|---|---:|---:|---:|---:|---:|---:|
|DXR|451.88|444.02|556.93|84989947|153094331|109330008|
|Vulkan|418.15|516.93|825.28|84989775|153094229|109330431|

連続するdispatchの境界で時刻を共有。バリアとキュー更新を含み、最終フィルタは区間外。
SSSの追加交差は材質区間で発行。レイ数は探索要求数で候補テスト数ではない。
Vulkan計数初回はフェンス待ちがタイムアウトし再走。回数画像の計測負荷は上表の時間から除外。

|条件|DXR ms|VK ms|線形RMSE DXR / VK|表示MAE DXR / VK (0–255)|
|---|---:|---:|---:|---:|
|通常48|1454|1768|0 / 0|0 / 0|
|DEEP 48 初期試作|1665|1818|0 / 0|未測定|
|GUIDE 48 初期試作|1700|1898|.00976 / .00973|未測定|
|PT 48|2102|1858|.00414 / .00414|.089 / .089|
|NRC 48|1575|1098|.00418 / .00418|.556 / .557|
|通常16|591|620|.06608 / .06610|3.263 / 3.263|
|DEEP+PT+NRC 16|626|613|.06645 / .06647|3.517 / 3.517|
|通常12|260|270|.08025 / .08029|4.158 / 4.158|
|DEEP+PT+NRC 12|447|370|.08057 / .08061|4.359 / 4.359|

12のみ区間タイムスタンプなし。初期試作はバイナリ分離・PTの寄与再利用追加前で、
同時点の通常48は1563 / 1804 ms。最終通常48の再走は22081 / 1068 msで
初回と各API内のPFMハッシュ一致。長い停止の原因は未特定。負荷変動が非常に大きく、
単発の差から速度改善は主張できない。12の併用はプロセス全体では5.68 / 8.71秒。
低sppは前景と壁のノイズが増え、同一sppの通常版よりも誤差大。全方式既定無効。

### 再現と制限

studio_ab.py dxr (または vulkan) native.rt 出力先 --spp 48 --selectors tree。
RT_STUDIO_NATIVE=1、RT_STUDIO_LUT=1。RT_STUDIO_TIMING=1 と RT_STUDIO_STAGES=1
で区間計測。以下はローカル適応キュー専用で、環境変数は未設定で無効。
通常版は別バイナリ。履歴は画面内同一画素のサンプル間のみ。1面は約31.64 MiB。

- RT_STUDIO_RAYS=1 はRGBを一次、継続とSSS、影の回数に置換。他の試作より優先。
  studio_metrics.py --rays counts.pfm または --reference ref.pfm test.pfm で集計。
- RT_STUDIO_DEEP=1 は受光側に直前の無彩色透過を保存する疎な2深度表。
  毛の最前・最後の間は再探索。原点と方向の近さは可視性保証にならない。
  光源空間の共有Deep Shadow Mapは未実装。今回有効なヒット率は未確認。
- RT_STUDIO_GUIDE=1 は拡散一次点で間接寄与の方向モーメントを更新し20%の余弦混合。
  混合密度で補正するが適応停止・相関を含む画像の不偏性は未証明。
- RT_STUDIO_PT=1 は間接光路の寄与と方向を輝度重み付きreservoirで選択。
  同一プリミティブ・近距離で奇数サンプルの経路末尾を再利用。GUIDEと併用時は方向も
  reservoir優先。ReSTIR PTの恒等シフト近似で、空間再接続・MIS再評価なし。
  遮蔽変化で偏る。履歴10面、DXR投入時のlocal使用量は通常約1.74 GBから併用約2.07 GB。
- RT_STUDIO_NRC=1 は固定ReLU特徴とバイアスからRGBをオンライン回帰する最小試作。
  拡散経路の画素寄与を予測し6回以上学習後、低残差時のみ終端。4回ごとに追跡する。
  位置・材質を共有する多層NRCではなく、被写界深度境界や未観測の高輝度経路で偏る。

sub1 173–177とIssue 22の178計画を確認。窓選択・双対評価の途中終了、Julia常駐、
直接記録は判定入力の処理費に関する結果。描画短縮とは別で、今回は段別の和を直接出力。
177の選択保存は1対除外で速度差が逆転したため採用保留。Issue 84 の空間近傍選択はこの画素内試作では未評価。

## 光源空間の透過表・影の間引き・ワールド共有・経路再接続

上の native 条件を継続。以下は DXR/Vulkan 共通の静止画用実験で全て既定無効。
通常バイナリと分離し、ローカル適応 Wavefront + native 毛髪で使用する。

- RT_STUDIO_LIGHT_MAP は可視な一次影の無彩色透過区間 [a,b] を
  光源側の [L−b,L−a] に変換。光源標本位置と方向の八面体符号で索引を引く
  疎な二深度 Deep Shadow Map。二次以降で同じ標本に近い場合のみ照会。
  毛束内・未観測距離・衝突不一致では再探索。面光源の異なる点を近似するため
  細線・別の遮蔽物を見逃しうる。層内分布を保存する完全な透過曲線ではない。
- RT_STUDIO_ROULETTE は可視性判定前の最大RGB寄与 c に対して
  p=clamp(sqrt(256c),1/8,1) で影を残し、生存した項を p で割る。
  独立一様乱数なら条件付き期待値は元の寄与。分散、擬似乱数の相関、
  有限精度、適応終了を含む画像の無偏性は保証しない。
- RT_STUDIO_WORLD はワールド位置を1/32単位のセルに分け、材質IDを含めた
  ハッシュで一次拡散面の局所回帰器を共有。法線・距離・反射率を照合し、
  方向のReLU隠れ1ユニットの入力2係数とRGB出力・バイアスをオンライン更新。
  予測対象は重み込み間接寄与。6標本未満または高残差では通常追跡。
  画素保持の重みを位置で共有する方式で、フレームを超える永続学習は未対応。
- RT_STUDIO_SPATIAL は水平ペアのリザーバーが選んだ拡散二次頂点を再接続。
  受光材質と法線を照合し、新旧の面積密度 q=cos受光 cos二次 / 距離² の比を
  [0.8,1.25] に制限。旧密度/(新+旧)で再利用を抽選し、寄与に新/旧を掛ける。
  遮蔽・透過変化時は通常追跡。これは局所的な balance MIS 近似であり、
  リザーバー選択後の全経路密度・複数候補の逆方向シフトを含む厳密MISではない。
  反射率の位置変化と近似シフトで偏りうる。

同一セルの所有者は atomicMax で画素番号から決定し、ディスパッチ間のバリア後に参照。
18面の履歴だけでフルHD約570 MiB。DXR投入時local使用量は1735217152から
2349481984バイトへ増加。参照回数を減らしても履歴更新費を回収できるとは限らない。

### 計測手順

RT_STUDIO_LUT=1 と既存のキャッシュ・ストリームを有効化し、
python experiments/renderer-performance/studio_transport.py native.rt out/pairs --spp 48
を実行。--features で方式を限定可能。RT_STUDIO_QUIET は単一GPUの利用率35%未満が
3回続くまで最大8秒待つ。プロセス起動後の負荷は固定できない。AB→BA順で全測定を
記録し、組ごとの試作/通常比を集計。初期化、読み戻し、CPU OIDN、Filmic EV−1現像を
除くGPU時間。失敗はログに残し、不完全な組を比率に入れない。
sub1 178 は幅別閾値で詳細保存を384→130件に縮小。1秒以上の新規事例なし。
Issue 22 の179計画も確認。長い停止を見落とさないよう今回の計測値は全件保持。

### Junkshop 実測結果

|API・上限|通常 ms (AB, BA)|4機能 ms (AB, BA)|対時間比の中央値|4機能の線形RMSE|表示MAE / P99|
|---|---:|---:|---:|---:|---:|
|DXR 48|1275.68, 1654.27|1488.60, 1452.14|1.022|.002378|.1175 / 2|
|Vulkan 48|1783.28, 1772.77|1981.21, 1954.68|1.107|.002362|.1175 / 2|
|DXR 12|318.09|371.91|1.169|.080415|4.199 / 33|
|Vulkan 12|349.62|398.25|1.139|.080457|4.198 / 33|

同一APIの通常48を参照。表示は8ビットRGB各要素の絶対差。48のPFMは各条件内で
2走のSHA256が一致。通常12の表示MAEは両APIで4.158。12は1組のみで、
併用による同等画質化も速度向上も確認できず。DXR 48は実行順で勝敗が逆転した。
個別の表ヒット率、接続成功数、各方式の単独寄与は未計測。
入力重み学習前の16上限で対時間比はDXR 1.139、Vulkan 1.104。
同試作の静穏待ち強化前にはVulkan 48併用で11088 msも観測。
静穏待ちだけの効果は未分離。500 msと48相当の同時達成には至らず、既定採用を保留。

## Junkshop 履歴圧縮・ヒット率・低spp

引き続き RTX 4070 Ti、Release、native.rt、1920×1080、深度4、seed 42。
RT_STUDIO_NATIVE、RT_STUDIO_LUT、シーンとBLASのキャッシュを有効化。
通常48を各APIの参照にし、適応上限別に線形PFMとCPU OIDN・Filmic EV−1を比較。
同じ乱数列の先頭を共有するため独立した正解画像への誤差ではない。

- WORLD/NRCのRGB切片・傾きと更新回数・残差の計8値を±65504に制限してFP16で保存。
  評価と学習はFP32。量子化で低残差判定や停止時点が変わりうる。
  空いた面に材質識別情報を移動し、SPATIAL併用時の履歴18→17面。
  1面33177600 B削減。DXRのsubmit時localは前回2349481984から2315927552 B。
- RT_STUDIO_HITS=1 で LIGHT_MAP、WORLD、SPATIAL を有効にして診断PFMを出力。
  studio_metrics.py --hits file.pfm で復号する。各画素は試行数＋4096×成功数、
  各値4095以内の条件でFP32に正確に入る。診断の追加面や時間は性能比較から除外。
  色画像用の現像を通さない。通常のレイ計数とは排他。
- RT_STUDIO_ROULETTE 単独は専用バイナリ。RT_STUDIO_AUTO で一次の焦点外領域、
  非拡散面・肌・金属の間引きを避ける。併用時は間接再利用も焦点付近の拡散面に制限。
  GPU上の材質と推定錯乱円による規則であり、シーン全体の速度を予測するものではない。
- RT_STUDIO_LENS は24 spp以下で元のR2レンズ列を維持し、焦点外の領域の
  平均を外れ値抑制済みの3×3近傍から再推定。焦点の反対側を除外し、深度差に応じて減衰。初回ヒットによる
  奥行き近似で輪郭のぼけや色移りは残りうる。等面積の環でレンズを層化する初期案は
  DXR 12の線形RMSEが0.08025から0.12775へ悪化し撤回。
- sub1 179・180を確認。固定枠は遅い例を保持しても追加メモリが増えた。
  整数化と遅延JSONは追加ピーク7.95→4.27 MB、記録中央値695→733 ms。
  圧縮と速度は独立に評価し、今回は全画素を別走で計数した。
  181の列別32ビット記録も実機では時間増。バイト転置の短縮は別ログ再生のみで移植保留。

### 48 spp 診断（成功 / 試行）

|API|光源空間表|間接予測による終端|再接続の遮蔽検査通過|
|---|---:|---:|---:|
|DXR|0 / 56071366|1293366 / 62149697|65650 / 66107|
|Vulkan|0 / 56072902|1291804 / 62149648|65657 / 66117|

間接予測は自画素を含み、他画素のモデルを引けた割合ではない。
再接続の分母は幾何・密度条件と抽選を通過した候補のみ。99.3%の通過率でも
全光路の99.3%を省けない。光源空間表はこの条件で採用しない。

### 速度と画質

48は従来の4機能＋AUTO＋LENS（48ではレンズ処理は停止）。
低sppはRT_STUDIO_AUTO=1 と RT_STUDIO_LENS=1 だけを追加。
通常・試作とも studio_ab.py で tree のみ、低sppの試作は通常版の取得後に
フィルタを変更して別走。GPU時間に初期化・CPU現像は含まない。
単発で実行順・外部負荷や初回コンパイルの影響があり、安定した高速化とは判定しない。

低sppの試行過程では、5×5で未処理の平均を参照すると明るい粒が広がった。
中心値より明るい近傍を除外すると暗部に偏り、DXR 12の表示MAEが5.74に悪化。
対称な重みでは4.15に戻ったが右下前景（x=1420..1829、y=810..1059）のMAEは
通常3.54に対し4.95。そこで最終版は各近傍の適応フィルタを再評価する。
追加の画像バッファは不要だが、焦点外で最大8回の追加評価がかかる。

|API・上限|通常→試作 GPU ms|線形RMSE 通常→試作|表示MAE 通常→試作（255階調）|
|---|---:|---:|---:|
|DXR 48|1390.66→1334.55|0→.000881|0→.025|
|Vulkan 48|1299.54→1366.50|0→.000873|0→.025|
|DXR 12|438.06→325.86|.08025→.07557|4.158→4.697|
|Vulkan 12|361.60→355.65|.08029→.07561|4.158→4.697|
|DXR 16|511.63→428.13|.06608→.06310|3.263→3.800|
|Vulkan 16|469.97→506.81|.06610→.06312|3.263→3.799|

最終DXR 12で右下MAE 4.94、16で2.82→4.17。低sppの線形誤差は減っても
OIDN後の表示誤差は悪化。軽量版はDXR 12で通常と同じlocal 1735217152 B。
500 msと48相当画質の両立は未達で既定無効。研究182の計画まで確認。

## 静止カメラの時間蓄積と再利用判定

Junkshop native.rt、RTX 4070 Ti、Release、1920×1080、seed 42、深度4、
Light Tree、毛髪LUT、シーン・BLASキャッシュ有効。ローカル適応キュー専用。
環境変数 RT_STUDIO_NATIVE=1、RT_STUDIO_LUT=1 で以下を実行する。

    python experiments/renderer-performance/studio_transport.py native.rt out/series --spp 12 --frames 4 --features LIGHT_MAP WORLD SPATIAL STOP WIDE INDEPENDENT

- RT_STUDIO_FRAMES=4 で同一カメラの12 spp上限を4回GPU常駐で処理。
  1から64まで指定可能。1回ごとに画像を解決し、最後の画像のみ読み戻す。
  studio_frames_ms は解決を含む各区間。Vulkanの最終画像書出しは総時間に含む。
  CPUの起動・読込・OIDNとFilmic現像はGPU時間に含まない。
- フレームをまたいで絞り、カメラ、光源、間接光の標本番号を連続にする。
  既存の平均、偏差平方和、早期終了フラグをGPU上に保持し、外れ値抑制前に
  レンズ積分を更新。異なるレンズ位置が別の物体を見ても同じ画素へ積算する。
  再起動やカメラ移動時の再投影は非対応。4回の合計を1フレーム時間と混同しない。
- WORLD の局所ニューラル回帰係数と近傍候補のリザーバーは同じシーケンス内で保持。
  ワールドセル索引は標本ごとに再構築し、同じセル内の他画素の係数も参照する。
  画素外のモデル利用だけを識別したヒット率は未測定。
- RT_STUDIO_STOP=1 は LIGHT_MAP と WORLD の画素別採用率を監視し、
  8試行以上かつ1/16未満なら残りのフレーム内で参照・更新を止める。
  次のフレームで再試行。計数には既存診断の第18面を使用。低ヒット率であっても
  後から有用になる履歴を逃しうる。全画面のメモリ解放やカーネル省略はしない。
- RT_STUDIO_WIDE=1 と SPATIAL で水平ペアから周囲8画素へ拡張し、
  最大4候補を順番に評価。遮蔽と面積密度比の検査を維持。近似MISのため偏りうる。
- RT_STUDIO_INDEPENDENT=1 は各4標本で光源CDFの順序を置換。反対側の絞り対が
  毎回CDF上で1/2離れる規則を崩し、面光源のUVにも独自の回転を使う。
  統計的な独立性や分散低減を保証しない。標本列が変わるので参照画像との差に
  経路再利用の誤差と乱数列による差が混在する。

sub1 182は列転置で記録224→145 msだが総時間79.23→79.67秒。
183は部分照会953→167 KBでも全復元費が増加。今回はフレーム境界だけを常時計測し、
画素別の統計は RT_STUDIO_HITS=1 の別走で確認した。両者の速度を混ぜない。

### Junkshop 静止画の実測

RTX 4070 Ti、Release、1920×1080、深度4、Light Tree、毛髪LUT、seed 42。
適応サンプリング上限12 spp × 4。GPU時間は各回のresolve込み、初期化・読戻し・
CPU OIDNは除外。Vulkanの累計には最終画像書き出しパスも含む。
RMSEは同じAPIの通常48 sppに対する線形値、MAEはOIDNとFilmic EV−1後の8 bit値。

|API・方式|各フレーム ms|累計 ms|RMSE|MAE|
|---|---|---:|---:|---:|
|DXR 時間累積|500.698 / 397.651 / 404.625 / 401.432|1704.411|0|0|
|DXR 再利用・標本変更併用|620.057 / 467.643 / 462.587 / 462.814|2013.106|0.06979|2.397|
|Vulkan 時間累積|472.041 / 455.764 / 454.318 / 449.469|1838.614|0|0|
|Vulkan 再利用・標本変更併用|413.877 / 381.482 / 383.200 / 370.678|1554.631|0.06975|2.395|

両APIで12 spp単独はMAE約4.16。時間累積のみは参照PFMとバイト一致した。
先行測定では同じ累積結果でも累計1165 / 1202 ms。負荷変動が大きく速度差は暫定。
500 msでの48 spp相当は未達。併用は既定無効。

別走の単発48 sppで、光源マップ照会は前回約5607万から約1378万に減ったが成功0。
末尾予測はDXR 705482/16321817、Vulkan 703561/16315806。前回約2.08%から
約4.32%へ上昇する一方、成功総数は約129万から約70万に減少。
再接続成功はDXR 65650→235572/237517、Vulkan 65657→235539/237489。
これらは全変更併用の比較で、候補探索費の回収や単独の効果は未確認。

### 12 spp単発の焦点距離別フィルタ

前節と同じ条件で RT_STUDIO_FRAMES は未指定。RT_STUDIO_FOCUS=1 はローカル適応版で
レンズのぼけ指標・法線・相対深度・輝度・標本分散で5×5近傍の平均を重み付けする。
既存LENSの近傍ごとの再解決を避ける。静止連続時は累積標本数に従って強度を下げ、
累計上限24を超えると従来の解決に戻る。移動再投影なし。単発時には過去画像なし。
SPATIAL併用時は候補1件に制限し、面積PDF比、法線と再接続方向、位置を追加検査。
これは近似で、WIDEより優先。ワールドキャッシュ等は未使用。

|方式|DXR GPU ms 全試行|Vulkan GPU ms|線形RMSE DXR / Vulkan|表示MAE DXR / Vulkan|
|---|---|---|---|---|
|通常|1061.99 / 324.06 / 441.75|369.16|.08025 / .08029|4.158 / 4.158|
|FOCUS|535.65 / 329.70 / 283.55|373.21|.06521 / .06510|3.208 / 3.206|
|FOCUS + RT_STUDIO_SPATIAL=1|1283.62|393.12|.06521 / .06510|3.208 / 3.206|

通常48 spp比の表示絶対誤差P99は33→25、右下領域(x1420:1830,y810:1060)の
MAEは約3.55→3.37。細部の平滑化リスクが残る。再接続によるRMSE改善は約0.00000026、
表示MAEはわずかに悪化。単独フィルタを推奨するが、時間の分散が大きく高速化は未確定。
sub1 184の方式別集計はログ再読167302→512 Bの実験。今回の数件のフレーム計測には
集計を追加せず全値を記録。#22の185は計画段階で確認。

### 12標本の絞り層化と間接成分の追加フィルタ

前節と同条件、前回のFOCUSを基準に履歴なし。RT_STUDIO_STRATA=1 は12標本ごとに
面積座標を6等分し、角度も半周6方向とその対に配置。画素ごとに乱数シフトする。
適応早期終了時は全層を網羅しない。通常48 sppと従来12 sppは標本列の先頭が共通で、
変更後は共通でないため、参照との差から独立試行分散は結論できない。
RT_STUDIO_INDIRECT=1 はFOCUSを含み、反射・屈折を含む二次以降の寄与を
float4一面（FHD 31.64 MiB）に集計する。他の履歴バッファ使用実験とは排他。
5×5の重みを共用し、暗部の間接成分に追加補正。輝点の拡散防止に近傍輝度を
中心の2倍+0.02で制限する近似。バイアスと細部消失の可能性あり。

sub1 185の圧縮列再利用は終了集計52.44→48.58 ms。今回は列圧縮なし。
186の空の拡散球の共通項消去は仕切りで破綻するためJunkshop全体には使わない。
[研究バックログ](transport-backlog.md)の次の検証順はArea ReSTIR、EARS、Surface Cache、Irradiance Gradients、
随伴重要度・Weight Window、ReSTIR PT Enhanced、Gradient-Domain PT、
影レイ束分割、Render Cache、Subspace Culling。層化はArea ReSTIRとは別。

初版のDXR表示MAEは3.217、輝度制限を全域で使うと3.678。最終版では線形輝度
0.025未満に追加処理を限定し、上限に近づくと輝度制限を緩和した。
暗部は参照表示RGB平均32未満、前景は前節の右下。時間はGPUのみ、単位ms。

|方式|DXR|Vulkan|線形RMSE DXR / VK|表示MAE DXR / VK|前景MAE|暗部MAE|
|---|---|---|---|---|---|---|
|FOCUS|459.27|323.18|.06521 / .06510|3.208 / 3.206|3.368 / 3.369|1.759 / 1.759|
|STRATA + FOCUS|485.71|333.18|.06857 / .06858|3.442 / 3.443|3.680 / 3.680|1.933 / 1.935|
|INDIRECT|397.28,493.28,380.07|298.28,301.37,312.47|.06437 / .06431|3.141 / 3.139|3.030 / 3.030|1.609 / 1.608|
|INDIRECT + STRATA|468.30|417.74|.06845 / .06847|3.391 / 3.392|3.466 / 3.466|1.784 / 1.785|

INDIRECT単独を試用推奨。各API内で3回同じPFM。速度優位、長時間安定性、48 spp同等性は未確定。

### 4次元カメラ候補と継続費用の学習（実験、既定無効）

前節のINDIRECT単独に下記を足す。ローカルの単発Studioのみ。
[Area ReSTIR](https://research.nvidia.com/publication/2024-07_area-restir-resampling-real-time-defocus-and-antialiasing)
からフィルム2次元とレンズ2次元の空間再利用を取り込んだ。RT_STUDIO_AREA=1。
新規偶数標本の輝度Lに対し t=1+0.5L/(L+0.1) を重みとして標本番号を1件保持。
横の画素で同じ画素内位置と瞳位置を復元し、対象画素で一次交差以降を再評価する。
同一画素幅での平行移動のヤコビアンは1。M件の候補から重み比例で選んだとき
sum(t)/(M*t_selected)を掛けると、固定候補集合に条件付けた選択平均は等重み平均。
寄与の再評価乱数は候補選択と独立という前提。適応停止、相関、後処理を含む
画像全体の不偏性は保証しない。時間再投影・光路頂点の再接続は対象外。
初版は0始まりの6,10番を交換。最終版は6,7番を同じ組から再生し、両方に
同じ補正を適用。各組の処理中は全画素で候補書き込みを停止する。

[EARS](https://gfx.cs.uni-sb.de/publications/rath-sig2022.html) の継続確率学習を
RT_STUDIO_EARS=1 で試す。3回の観測機会後、拡散経路の第3交差以降について
画素ごとに継続寄与の二乗和と探索回数を蓄積。確率pの生存時に寄与を1/p倍し、
二乗統計には補正後の二乗×p、費用には実際の継続探索回数/pを加える。
局所予算 b=0.02+0.15×平均輝度、p=clamp(sqrt((二乗和+b²)/(費用+1))/b,0.55,1)。
探索数は費用の代理。原論文の分岐増殖や大域固定点反復は含まないEAR限定版。
追加float4面はINDIRECT基準で各2面、併用で4面（FHD 126.56 MiB）。
診断はINDIRECTを外しRT_STUDIO_RAYS=1で別走し、画質評価や時間には用いない。

sub1 187の中心円板遮蔽の区間和と188の方位FFTは、球内の対称性と環内の
反射率一定を仮定する。Junkshopでは成立しない。#22の189計画も確認。

189は変更位置固定の塗装更新。高反射時に有利だが、静止単発では更新がなく不採用。

RTX 4070 Ti、Release、Junkshop 1920×1080、seed 42、深度4、適応上限12 spp。
初期化・読戻し・CPU OIDNを除くGPU時間。誤差は通常48 spp比、表示はOIDN後Filmic EV−1。

|方式|DXR ms|Vulkan ms|線形RMSE DXR / VK|表示MAE DXR / VK|
|---|---|---|---|---|
|INDIRECT基準|396.14|387.80|.06437 / .06431|3.141 / 3.139|
|EAR|405.44|306.65|.06438 / .06429|3.168 / 3.166|
|Area対向組|285.75|305.88|.06564 / .06557|3.179 / 3.178|
|初版併用|447.75,465.45,455.50|313.46,288.41,292.43|.06578 / .06553|3.209 / 3.208|
|対向組併用|4927.07,264.29,258.59|630.43,286.90,601.96|.06592 / .06580|3.207 / 3.206|

対向組併用の前景MAEは3.030→3.111 / 3.030→3.112。各API内で3回とも同一PFM。
DXR初回の標本別GPU時間は36〜705 ms、変動原因は未特定。500 msの安定化は未達。
別走の継続＋SSS本数はDXR 41229490→37564345、VK 41230158→37565110。
影は29390235→27717707 / 29390881→27718625。継続系は約8.9%減ったが
参照誤差が増え、総時間の改善を確認できないため両方とも既定無効。

### Wave集約・材質共有・同期範囲の比較

RTX 4070 Ti、Release、Junkshop native.rt、1920×1080、適応上限12 spp、seed 42、
深度4。studio_ab.py --spp 12 --selectors tree、NATIVE、LUT、INDIRECT、TIMING、
SCHEDULEを有効にしCACHE・SNAPSHOT・STREAMに同じ既存キャッシュを指定。
前節のArea/EARは無効。基準は同じビルドで下記スイッチを全て未設定にしたもの。

- RT_STUDIO_WAVE=1 は4つの8 bitカウンタを1整数のままWave内で加算・排他的累積和。
  64スレッド以下なので各桁の和は64以下。非空Waveの先頭だけが共有加算する。
  Wave間の順序は任意。グループ同期は維持する。実際のAtomic命令数は未計測。
- RT_STUDIO_PARTITION=1 はVulkanのVK_NV_shader_subgroup_partitionedとshuffleで
  同じ材質IDの先頭が読み込んだ情報を共有。UV、法線、毛髪軸は個別に評価。
  拡張列挙とcomputeのsubgroup操作を照合。Vulkanの2つのシェーダー実験は
  標準.waveのみ。research、rouletteは従来経路。spirv-valと分割命令の存在を確認。
- RT_STUDIO_SYNC=1 はローカルのステップ間に限り、DXRはOPTIONS12とList7を確認し
  Enhanced Barriersでcompute UAV間を同期。Vulkan 1.3はSynchronization2で
  compute storage書込→読書きに限定し、不要な間接引数読み取りを外す。
  転送・最終出力・グローバルキューは既存同期。待ち時間単体は未計測。

各行はGPU ms。初期化、CPU読戻しとOIDNは除外。別プロセスで実行し順序を交替。
単独は各1回のみ。最初の併用は個別有効化ログを追加する前。以降は有効化をログ確認。

|API|通常5回|併用5回|中央値 通常→併用|Wave単独|同期単独|材質単独|
|---|---|---|---|---|---|---|
|DXR|397.964,424.866,443.785,456.610,759.722|453.171,425.007,394.779,422.822,444.208|443.785→425.007|419.787|336.191|対象外|
|Vulkan|301.916,399.780,351.121,298.444,342.895|293.660,348.184,345.787,373.852,369.311|342.895→348.184|404.256|322.640|308.047|

25出力は各API内で基準PFMとバイト一致。併用の500 ms超過は両APIとも0/5。
DXR中央値4.23%短縮、Vulkanは1.54%増。負荷変動に対して差が小さく全て既定無効。
長時間の安定性、他機種、検証層での同期検査は未確認。
sub1 190は環応答の代表列共有、191は鏡映と周波数分割。前者は共有相手がないと
索引が純増し後者は過分割で起動費が増す。室内で環対称性は仮定せず材質ID一致だけを使った。

### Work Graphsの影キューとBounded VNDF（試験、既定無効）

[Work Graphs](https://devblogs.microsoft.com/directx/d3d12-work-graphs/) はDXRの
RT_STUDIO_GRAPH=1。OPTIONS21、Shader Model 6.8、CommandList10を確認する。
通常のローカルWavefrontで材質評価後のUAVバリアを維持し、QueueShadowが
64画素タイルの件数を読み、非空のときだけTraceShadowへ先頭番号を出力。
交差と材質評価は従来のCompute。既存処理も空タイルは即時returnするため、
影レイ総数が減るわけではない。準備時のグラフ作業領域は5,762,184 B。
未対応時はComputeに戻る。studio_graph=1のログで起動を確認する。
DXILでallocateNodeOutputRecords、outputComplete、TraceRayInlineを確認。

[Bounded VNDF](https://gpuopen.com/download/Bounded_VNDF_Sampling_for_Smith-GGX_Reflections.pdf)
はDXRとVulkanのRT_STUDIO_BVNDF=1。等方Smith-GGX反射の上半球視点だけに適用し、
異方性塗膜、毛髪、透過は変更しない。視線余弦をv、s=sqrt(1-v²)、粗さをαとして
k=(1-α²)(1+s)/(1+s+α²(1-s))。実装はkに1e−6を加え1で制限。
伸縮後の視線余弦cに対し球冠の下端を−cから−kcへ変更し、経路重みに面積比
(1+kc)/(1+c)を掛け、MISの両側で方向PDFをこの比で割る。
BRDF評価中の従来密度因子は変えない。tests/studio_vndf.py の倍精度512²中点則は
視線5×粗さ6条件で単一散乱の白色炉積分差が最大0.000620未満。
有限格子の照合であり連続積分の証明ではない。DXILとSPIR-Vのシェーダーに
有効化判定が残る。最終SASSのレジスタ数やメモリ取引は未確認。

#### 条件と測定の分離

前節と同じRTX 4070 Ti、Release、Junkshop native.rt 1920×1080、seed 42、
深度4、上限12 spp、INDIRECT=1、Wave集約と同期変更はOFF。キャッシュ有効、
毎回別プロセス。初期化・読戻し・CPU OIDNを除くGPU時間。通常3回と
RT_STUDIO_QUIET=1の3回を区別した。後者はGPU利用率35%未満を3回確認、
8秒で待機を打ち切るので描画中の負荷を保証しない。待機はGPU時間外。
再現には studio_ab.py API SCENE OUT --spp 12 --selectors tree を各設定で実行し、
同じ条件のログを studio_metrics.py --logs で集計する。フレーム時間と
RT_STUDIO_STAGES=1、RT_STUDIO_RAYS=1、RT_STUDIO_GLOSS_COUNTS=1 は別走。
後二者はINDIRECTを外し、PFMを --rays と --gloss で読む。

|候補・探索|DXR 従来→制限|Vulkan 従来→制限|
|---|---|---|
|最終段を除くGGX候補|8253529→8287674|8253501→8287839|
|裏向き候補|427386→190931|427420→190942|
|継続とSSS|41229490→41606865|41230158→41607585|
|影|29390235→29534972|29390881→29535899|

裏向き率は約5.18%から2.30%へ低下。従来は裏向きなら重みゼロで次の探索を
発行しない。有効な標本が増え、継続・SSSは約0.92%増えた。
48 spp参照に対する線形RMSEはDXR 0.064366→0.064973、Vulkan 0.064305→0.064994。
OIDN・Filmic EV−1後の表示MAEは各3.141→3.154、3.139→3.154。
参照は従来の乱数列を共有するため、独立シード間の分散の優劣は未確定。
Work Graphs有無のPFMは同じサンプラー内でバイト一致。

|別走1回|交差 ms|材質 ms|影 ms|完了時ローカルメモリ B|
|---|---:|---:|---:|---:|
|DXR基準|150.03|105.61|225.02|1768968192|
|DXR Graph|122.00|96.92|185.56|1775783936|
|DXR BVNDF|106.04|95.87|158.89|1768968192|
|DXR併用|1051.01|1295.66|1574.64|1775783936|
|Vulkan基準|94.47|90.52|171.92|3383603200|
|Vulkan BVNDF|101.32|98.88|186.94|3383603200|

各段にキュー・同期の費用を含み最終解決は含まない。DXGIとVK_EXT_memory_budget
の完了時推定はピークではない。DXR併用では全段が遅延したため、影だけを
原因とは特定できない。sub1 192〜195は対称な環の縮約、周波数別の求解、
残差上界の共有と局所成分分離。Junkshopに同じ回転対称性はなく適用を見送り。
196も面積上界で走査が減っても総時間で残差融合に届かず、一般室内に転用しない。

#### JunkshopのGPU時間（ms）

|方式|通常3回|QUIET指定3回|全6回中央値|P95=P99|500 ms超過|
|---|---|---|---:|---:|---:|
|DXR 基準|400.07,454.38,269.83|445.93,357.96,371.58|385.83|454.38|0|
|DXR Graph|509.57,3871.63,348.63|3753.11,487.75,488.47|499.02|3871.63|3|
|DXR BVNDF|453.35,425.70,346.13|345.35,284.39,445.37|385.92|453.35|0|
|DXR 併用|477.83,387.64,292.49|378.09,466.86,3068.28|427.25|3068.28|1|
|Vulkan 基準|401.79,351.00,419.81|411.32,310.61,375.33|388.56|419.81|0|
|Vulkan BVNDF|401.04,311.87,321.85|374.86,379.33,4507.85|377.09|4507.85|1|

全6回の要約は2つの開始条件を含む。最近順位法でP95、P99は最大値。
DXR GraphのQUIET初回と併用最終回は待機上限時もGPU使用率100%。
Vulkan BVNDF最終回は開始判定7%だった。最後の2件はCPU側のビルド確認とも
時間帯が重なる。外れ値を除外せず、因果関係は未確定。どちらも既定に採用しない。

## 毛髪定数と光源木と深度別特殊化

Native AABB の通常 Wavefront 向け。各環境変数は設定で有効、解除で無効。
診断用の別シェーダーや Work Graphs には適用を保証しない。
ログの studio_variants は以下の順。

- RT_STUDIO_FIBER は半径ベクトルの二乗長を CPU で求め、DXR は UV、Vulkan は法線の
  毛髪専用レコードの空き成分へ格納する。51,328 本で追加バッファ 0 B。
  長さも保存した初案は 基準と異なる画素が DXR 72,098、
  Vulkan 68,218、線形 RGB RMSE 0.0005692、0.0004291 となり撤回。
  どちらも単独と三案併用で同じ画像。正規化と長さ比較を GPU 側に残した。
- RT_STUDIO_LINKS は左右のスコア計算で得た子番号を保持し、選んだ側の再読込を省く。
  checker の DXIL dump で材質段の静的 bufferLoad 呼出しが 178→177。
  キャッシュヒットやレジスタ生存期間も変わり得る。実メモリ転送の削減率ではない。
- RT_STUDIO_BOUNCE は材質段だけを一次・中間・最終に分け、PSO を 2 個追加。
  深度 1 は汎用段。中間の乱数には実際の深度を使う。LINKS 併用の DXIL では
  同じ数え方で 156、177、155。Vulkan は SpecId 85〜87 で切替。

sub1 #22 と研究 197〜199 を確認。半周累積和は 32 環で準備 4.933→2.850 ms、
8 環では総時間が逆転。非対称な室内の光源木に環の対称性を仮定しない。
198 の校正費、199 の一時領域固定化が再利用時に逆転する例を踏まえ、初回と連続測定を分離。
200 の共有メモリ案も 31 列で再計算負担が逆転。木の上位段の共有は別実験に残す。

RTX 4070 Ti、Release、Junkshop 1920×1080、適応上限 12 spp、深度 4、
studio_ab.py --selectors tree --spp 12。RT_STUDIO_ 接頭辞で NATIVE、TIMING、
SCHEDULE、LUT、INDIRECT を設定し、CACHE、SNAPSHOT、STREAM は同じローカルディレクトリ。
基準と FIBER + LINKS + BOUNCE の比較。既定では全て無効。GPU 時間に初期化、
CPU 側の定数生成や OIDN 現像は含まない。単発は併用→基準→基準→併用→併用→基準の順。
各条件3回の P95/P99 は最近順位法で最大値になる。

|単発 GPU ms|3 回|中央値|500 ms 超|プロセス起動等を含む draw_seconds|
|---|---|---:|---:|---|
|DXR 基準|401.77,371.85,273.12|371.85|0|6.14,5.89,7.32|
|DXR 併用|403.69,563.73,1402.47|563.73|2|47.06,6.42,8.55|
|Vulkan 基準|304.81,345.17,1264.46|345.17|1|10.40,7.54,10.44|
|Vulkan 併用|313.13,308.75,301.96|308.75|0|45.58,8.88,8.47|

同じ API の単発基準に対し DXR は線形 PFM 一致、Vulkan は 169 / 2,073,600 画素が変化。
線形 RGB RMSE 0.000001956、最大絶対差 0.004159。両 API とも LINKS 単独、BOUNCE
単独では一致した。単独の GPU ms はこの順に DXR 462.62,585.74、Vulkan 385.00,309.68
（各1回）。長さも保存した旧 FIBER 単独では DXR 7156.47、Vulkan 8073.45 ms の
外れ値も観測した。負荷変動と処理差は分離できず、旧案は上の集計に含めない。

STAGES 別走、交差 / 材質 / 影の順で GPU ms。DXR 基準 91.44 / 73.51 / 109.45、
併用 2600.42 / 2342.58 / 1866.87。Vulkan 基準 82.37 / 80.27 / 140.88、
併用 2699.91 / 3079.11 / 3096.10。併用 Vulkan は開始判定で 8 秒待っても使用率 100%、
DXR は開始時 8%。全段が悪化し、個別の効果を判定できない。完了時の local は各 API 内で
変化なし（DXR 1,768,968,192 B、Vulkan 3,383,603,200 B）。ピークではない。
計数用 DXR は別バイナリなので、今回の 3 変更を適用したレイ数比較は未実施。

### 常駐フレームと採否

QUIET と FRAMES=10 を追加し、基準→併用→併用→基準。各回とも起動直後の
フレームも残す。studio_metrics.py --frames に同条件のログ 2 個を渡して集計。
読み戻しは各回の最終画像だけ。P99 は最大値。

|20 フレーム|中央値 ms|P95 ms|P99 ms|500 ms 超|
|---|---:|---:|---:|---:|
|DXR 基準|254.03|1258.16|1315.07|2|
|DXR 併用|393.64|1160.49|1415.25|3|
|Vulkan 基準|293.57|1387.84|1563.56|5|
|Vulkan 併用|274.21|314.58|333.28|0|

Vulkan 中央値は 6.6% 短縮。ただし後半 10 枚だけでは基準 270.38 ms、併用 270.64 ms
と同程度。前半は基準・併用とも開始待ちが上限に達した。専有時の改善は未確認。
DXR は中央値が 55% 悪化。常駐の最終画像は DXR 一致、Vulkan は 475 画素で
線形 RGB RMSE 0.000001680（全画面）。単発初回を OIDN と Blender の EV −1 で現像した
8 bit RGB は DXR 一致、Vulkan は 15 画素、最大 1 階調差。別視点での保証はない。
sub1 201 も 4 点間隔と 16 点間隔で再計算の採算が変わる。半周表の間引きは
左右の子が両方必要な今回の光源選択には使わない。

追加の切り分けは各 10 フレーム、表順。各欄は中央値 / 最大 ms / 500 ms 超過枚数。
上の 20 枚には混ぜない。

|条件|DXR|Vulkan|
|---|---|---|
|Fiber|243.95 / 454.97 / 0|264.50 / 318.66 / 0|
|Links|239.36 / 439.17 / 0|258.22 / 293.85 / 0|
|Bounce|362.82 / 532.34 / 1|256.15 / 305.50 / 0|
|LinksBounce|363.24 / 573.39 / 1|254.51 / 401.83 / 0|
|Base3|238.02 / 439.35 / 0|255.69 / 300.72 / 0|
|Links2|236.38 / 459.80 / 0|254.82 / 367.46 / 0|
|FiberLinks|236.95 / 450.05 / 0|262.44 / 356.89 / 0|

Base3 は基準の再測定、Links2 は Links の再測定。直近の差は両 API とも 1% 未満。
DXR の Bounce は単独でも遅く、PSO 切替費と実行効率の分離が今後の課題。
Vulkan で最終画像の一致を重視するなら Fiber を外す。3 機能とも既定化を見送る。

終了時に sub1 202 と #22 の追記も確認。方位順の warp 共有は間隔 16 の検査で
4.06〜16.84% 短縮したが間隔 4 の逐次に届かない。光源木ではレーンごとに
左右への分岐が異なり方位の連続性を仮定できないので、そのままの移植は保留。

## 局所影キューの比較

Junkshop、RTX 4070 Ti、Release、1920×1080、適応上限 12 spp、深度 4、静止カメラ。
前節の NATIVE、LUT、INDIRECT、キャッシュ、SCHEDULE と QUIET を使用。studio_ab.py に
API、native.rt、出力先、--selectors tree --spp 12 を渡す。フレーム列は
RT_STUDIO_FRAMES=10 で最終画像だけを読み戻す。単発の段階計測は FRAMES を解除し
RT_STUDIO_STAGES=1 を設定。GPU 時間に CPU の準備、読み戻しや現像を含めない。

RT_STUDIO_LOCAL は次のどれか一つ。局所キュー専用で前節の 3 機能と排他。

- root は根の左右のスコア用 float4 計 6 個（96 B）を 6 レーンで読み、グループ同期して共有。
  深いノードは通常の読込。子番号を抽選後に読み直す処理はこの比較では残した。
- direction は影方向 X/Z の符号、light は選ばれた光源番号の下位 2 ビットで局所 4 分類。
  複数候補なら最終採択した番号を使う。タグの衝突は許す。サンプル、確率と画素 ID は保持。
  同一分類が 64 個中 60 個以上を占める密なブロックでは従来の並べ替え省略も維持。
- 32 / 64 / 128 は影の交差段だけ 8×4 / 8×8 / 8×16。元の 64 画素キューを半分ずつ、
  そのまま、または 2 本ずつ読む。光路生成・材質・フィルタの幅は固定。
  DXIL dump の NumThreads と Vulkan SPIR-V の SpecId 113 を確認。既定幅は 64。

DXR の RT_STUDIO_BOUNCE は clone で同じ材質バイナリの PSO を 3 個作り、
first / middle / last で該当段だけを別コードにする。full は全段特殊化。
いずれも PSO 設定回数と Dispatch 数は同じ。ドライバーによる同一コードの内部共有は未確認。
checker 材質 DXIL のサイズは汎用 / 一次 / 中間 / 最終で 54580 / 51936 / 54584 / 38488 B。
静的 bufferLoad 数は 178 / 157 / 178 / 156。サイズや命令数だけでは遅延を説明できない。

sub1 203 は端点再加算を約 18% 削減しても計画込みで固定 4 が最速。204 は部分遮蔽の
連続区間化で準備込み 14.71〜49.19% 短縮したが位相ずれで連続性が崩れる。
任意形状の影を省く根拠にはせず、今回は局所的に順序だけを変え、分類費込みで測った。

常駐10枚、中央値 / 最大 ms / 500 ms 超の枚数。64b は基準の再測定。

|条件|DXR|Vulkan|
|---|---|---|
|64|246.59 / 273.76 / 0|262.14 / 314.62 / 0|
|clone|246.13 / 489.32 / 0|—|
|first|371.74 / 409.99 / 0|—|
|middle|376.80 / 508.21 / 1|—|
|last|377.41 / 2413.51 / 1|—|
|full|366.77 / 410.62 / 0|—|
|root|238.24 / 366.04 / 0|254.03 / 307.38 / 0|
|direction|236.88 / 474.06 / 0|250.98 / 291.38 / 0|
|light|253.27 / 338.31 / 0|268.58 / 309.64 / 0|
|32|234.95 / 269.37 / 0|267.72 / 315.76 / 0|
|128|382.36 / 3466.34 / 3|250.05 / 290.43 / 0|
|64b|244.70 / 412.86 / 0|270.68 / 353.46 / 0|

別走各1枚、交差 / 材質 / 影 / 全体 ms。段階外の解決処理等で合計は異なる。

|条件|DXR|Vulkan|
|---|---|---|
|64|155.55 / 116.00 / 193.78 / 467.52|85.83 / 90.17 / 180.42 / 373.27|
|first|130.24 / 101.04 / 375.94 / 609.42|—|
|full|135.26 / 100.23 / 343.33 / 581.01|—|
|root|130.80 / 91.79 / 170.53 / 395.35|89.62 / 96.37 / 183.10 / 387.25|
|light|82.75 / 77.65 / 121.12 / 283.71|77.78 / 91.78 / 162.43 / 354.30|
|direction|137.35 / 106.57 / 144.98 / 391.64|88.08 / 90.40 / 176.77 / 372.85|
|128|127.91 / 100.47 / 191.55 / 422.33|77.71 / 83.01 / 115.67 / 283.48|
|32|167.40 / 99.95 / 163.53 / 433.89|71.47 / 82.26 / 140.88 / 302.48|

単発と常駐 10 枚の最終 PFM は、それぞれ同じ API の 64 と SHA-256 一致。
DXR は clone の中央値が基準並みで、どの段でも異なる材質バイナリを入れると遅延を再現。
単発 first / full は材質段より、同じシェーダーを使う直後の影段の経過時間が増えた。
PSO 個数だけでは説明できず、異なるコードへの切替と関連するが、同期や命令キャッシュ、
ドライバー内部の挙動は未分離。特殊化は既定無効を維持。

最初の 10 枚の中央値が最小だった幅で別途 20 枚を連続実行。
DXR 32 は中央値 197.87 ms、P95 251.81、最大 268.18、超過 0/20。
Vulkan 128 は中央値 1194.08 ms、P95 1391.36、最大 2056.99、超過 19/20。
開始前 GPU 使用率 7% でも遅延した。別の負荷との因果は未確定。
静止画の累積と適応停止が進むので 10 枚列と 20 枚列の中央値を速度比に使わない。
どの候補も汎用の既定変更を裏付ける結果ではない。試験幅は影段のみで、二次レイの
全画面ソート、上位複数段の共有、SASS とハードウェアカウンターは未検証。
sub1 205 は部分環の直接抽出を実証したが 64 環では全半径で構築費が悪化し、
任意形状の省略に適用できない。

### 終点と木の分岐で影を分類する

[Meister ほかのレイ並べ替え研究](https://arxiv.org/abs/2506.11273) は
二次レイの終点を推定して並べ替える際の探索時間と並べ替え費を区別する。
ここでは論文の完全再現は行わず、遮蔽検査の終端が既知の影レイに考え方を応用。
RT_STUDIO_LOCAL=endpoint では org + dist × dir を Light Tree の根の左右の
中心の中点で X/Z 方向に 4 分類する。光源上の目標点であり、実際の最初の遮蔽位置は未知。
branch は木をたどる最初の左右 2 分岐を使う。候補が複数なら後者は分類せず従来順。
どちらも分布や可視性を近似せず、局所キューの順序だけを変更。全画面ソートは不要。
研究 206 は周期発光を仮定できる場合の縮約。未検査では一点の変更で破綻し、
Junkshop の非周期照明に適用しない。同一方式でも速度差が出るため比較の前後に 64 を配置。

各 20 枚。中央値 / P95 / 最大 ms / 500 ms 超過枚数。前節の追加測定も掲載。
choice は DXR 32、Vulkan 128。失敗した回を再試行で置き換えない。

|順序|DXR|Vulkan|
|---|---|---|
|rtchoice|197.87 / 251.81 / 268.18 / 0|1194.08 / 1391.36 / 2056.99 / 19|
|epq64|199.93 / 268.15 / 449.26 / 0|209.74 / 282.05 / 296.66 / 0|
|epqendpoint|204.23 / 280.87 / 340.21 / 0|218.39 / 292.51 / 317.53 / 0|
|epqbranch|1203.95 / 2231.23 / 2943.87 / 18|待機上限で失敗|
|epq64b|326.45 / 4668.31 / 4678.12 / 8|208.06 / 280.75 / 325.77 / 0|
|repqbranch|205.68 / 268.11 / 482.65 / 0|217.89 / 299.42 / 303.57 / 0|
|repq64|211.81 / 274.89 / 430.32 / 0|218.77 / 295.60 / 324.37 / 0|
|repqchoice|202.18 / 259.27 / 411.41 / 0|203.83 / 271.01 / 282.47 / 0|

epq は初回、repq は再測定。Vulkan は外側のフレーム数だけで待機期限を決めていた。
内部 20 枚を単発同様に 30 秒で打ち切ったため、repq では内部枚数にも従って
期限を設定（1 枚のときは従来通り）。待機の失敗で計測を捨てる問題への対処であり、
GPU を速くする変更ではない。修正後に 30 秒超のバッチは再現していない。
成功した各 20 枚列の最終 PFM は同一 API の epq64 と全て一致した。
方向分類に対する終点・分岐の優位は未確認。repq64 比で幅選択は DXR 4.5%、Vulkan 6.8%
短縮したが、Vulkan は初回と逆転している。負荷を固定できず、継続的な 500 ms 達成は未確認。
sub1 207 の同一処理対照、208 の小規模での勝数と平均の逆転からも、単一の中央値で
既定値は決めない。混合周期の縮約は任意光源配置には仮定しない。
[Wavefront の分岐とレジスタに関する研究](https://research.nvidia.com/publication/2013-07_megakernels-considered-harmful-wavefront-path-tracing-gpus)
は処理を分ける理由を示すが、今回の深度別の追加分割でレジスタが減った証拠はない。

## 影段の軽量化と実行待ち

[PBRT の Wavefront 実装](https://pbr-book.org/4ed/Wavefront_Rendering_on_GPUs/Path_Tracer_Implementation)
のように影段を分けると材質評価と交差判定の実行資源を分離できる。
[Laine ほか](https://research.nvidia.com/publication/2013-07_megakernels-considered-harmful-wavefront-path-tracing-gpus)
が指摘した分岐とレジスタ負担を考慮し、キューの転送を省く案と分けたまま軽くする案を比較。
前節の局所 Wavefront と同条件。RT_STUDIO_LOCAL で選択する。既定は 64。
診断用の研究シェーダー、グローバルキュー、特殊化などとの併用は対象外。

|値|処理|主要 Dispatch 数 / 枚|
|---|---|---:|
|64|交差、材質、影の 3 段|144|
|lean|ネイティブ影専用。毛髪の色付き透過と LUT を残し、代理形状や深い影の記録経路を除去|144|
|tail|最終バウンスだけ材質段で可視性まで処理。他は lean|132|
|inline|全バウンスの影を材質段へ統合|96|

深度 4、適応上限 12 spp。解決などは上の回数に含まない。統合した各段は
影キューの生成と次の PSO 設定・Dispatch・バリアを省く。光源サンプルを減らさない。
非圧縮時の影レイ 1 件につき起点・方向・寄与の float4 を各 3 個書いて読み直す
計 96 B の論理アクセスを省く。実 DRAM 転送量や VRAM 確保量の減少ではない。
checker DXIL は 12204 → 8464 B、静的 bufferLoad 36 → 24（64 → lean）。
統合版の段階別計測も時刻境界は残す。影の費用は材質段に移り、空の影段は時刻記録の差。

studio_metrics.py の --logs / --frames はフェンス待機合計と GPU 区間総時間も別に出力。
前者は CPU で待機した経過時間で、提出済みの準備・転送・他処理の影響も受ける。
差分だけで GPU のアイドル時間や RT コアの待機時間は決定できない。
tools/studio_gpu_load.ps1 -Samples 120 | Export-Csv load.csv で Windows の 3D エンジンごとに
両レンダラーとその他の利用率を記録。任意の -LabelFile には試行名を 1 行、終了時は done。
カウンターは概算で合算が 100 を超える場合や、区間途中のプロセス起動を逃す場合がある。

sub1 209〜211、#22 を確認。周期場の統計だけを返す転送削減は全画素が必要な用途には
直接使えない。211 では比較基準自体の融合と測定期間が変わり速度差を分離できず、
今回も同じ実行ファイルで基準を前後に反復し、負荷の異なる時間帯を区別した。

単発、交差 / 材質 / 影 / GPU 全体 / CPU フェンス待機 ms。64b は 64 の再測定。

|試行|DXR|Vulkan|
|---|---|---|
|shp64|730.44 / 864.10 / 859.01 / 2455.75 / 4278.47|1151.47 / 1245.61 / 1948.62 / 4602.41 / 10781.70|
|shplean|1057.14 / 1312.44 / 1473.89 / 3884.05 / 4558.10|2039.10 / 2964.05 / 3921.73 / 8952.98 / 13870.40|
|shpinline|796.49 / 1773.51 / 0.02 / 2572.21 / 4529.73|780.91 / 1823.62 / 0.01 / 2621.79 / 4098.04|
|shptail|1360.01 / 928.72 / 713.86 / 3004.79 / 4605.47|79.35 / 117.83 / 100.14 / 303.84 / 3641.29|
|shp64b|139.38 / 116.48 / 187.16 / 445.23 / 485.57|75.08 / 88.91 / 148.32 / 319.46 / 510.10|

常駐 10 枚、中央値 / 最大 ms / 500 ms 超過枚数 / 他プロセスの利用率 (%)。

|試行|DXR|Vulkan|
|---|---|---|
|shq64|251.81 / 353.37 / 0 / 13.7 (n=2)|271.84 / 314.71 / 0 / 15.5 (n=3)|
|shqtail|2875.33 / 6735.49 / 10 / 93.1 (n=22)|285.11 / 3269.74 / 3 / 79.8 (n=7)|
|shqinline|3409.62 / 3618.59 / 10 / 89.1 (n=25)|2222.09 / 6093.37 / 6 / 91.6 (n=13)|
|shqlean|325.83 / 360.77 / 0 / 3.6 (n=3)|261.44 / 300.92 / 0 / 5.1 (n=3)|
|shq64b|248.88 / 308.80 / 0 / 6.0 (n=2)|262.79 / 325.69 / 0 / 5.6 (n=3)|

常駐 10 枚、中央値 / 最大 ms / 500 ms 超過枚数 / 他プロセスの利用率 (%)。

|試行|DXR|Vulkan|
|---|---|---|
|shrinline|239.03 / 375.18 / 0 / 2.6 (n=3)|236.36 / 336.63 / 0 / 3.2 (n=3)|
|shr64|233.66 / 371.74 / 0 / 5.0 (n=2)|263.33 / 304.44 / 0 / 3.7 (n=2)|
|shrlean|247.84 / 434.60 / 0 / 6.2 (n=3)|260.21 / 308.30 / 0 / 4.5 (n=3)|
|shrtail|247.40 / 451.88 / 0 / 6.1 (n=2)|259.94 / 308.46 / 0 / 5.3 (n=2)|

上の常駐表は試行順。shq と shr は同じバイナリ。利用率はレンダラーが 1% 以上の
3D エンジンの観測区間で、同じエンジンの他プロセス合計の中央値（n は観測数）。
サンプル時刻は GPU タイムスタンプと厳密には対応しない。短い試行では数点しか取れない。
shqtail の DXR は GPU 全体 34489.86 ms、フェンス待機 35635.2 ms、その間の呼び出し
スレッド CPU 時間は 15.625 ms。他プロセス 93.1% に対しレンダラー 3.4%。
開始前使用率 17% でも実行中の競合を避けられなかった。shqinline の Vulkan は
同一バッチで先頭 6093 ms、最後 199 ms。GPU 競合の寄与が大きく、これらの差を
シェーダーだけに帰属できない。キャッシュミス、RT コアや Warp の停止理由は未取得。

shr の inline は同じ組の 64 比で Vulkan 中央値 10.2% 短縮、DXR は 2.3% 悪化。
全候補ともこの組では 500 ms 超過なし。ただし Vulkan の最大値は基準より増えた。
10 枚の P95 と P99 は最大値。単発の全条件と常駐各組の最終フレームで API ごとに
基準と PFM の SHA-256 が一致。単発 64、lean、inline は OIDN + Blender EV −1 の
PNG も同一。既定は変えず、Vulkan の inline を追加検証候補とする。
sub1 212〜213 は非負和での桁落ち防止と周期圧縮でのビット一致を検証したが、
全画面の任意の影に周期性を仮定できない。今回の省略は同じ光線の中間記録に限定。

## バウンス別の影統合と非同期送信

RTX 4070 Ti、Release、Junkshop 1920×1080、静止、native hair、tree、適応上限12 spp、深度4。常駐10枚の各GPU時間、最後だけ読戻し。初期化、競合回避待ち、OIDN、表示変換は含めない。各列は基準→試験の中央値 ms（最大）。2回目は試験を先行。

| API | 1回目 | 2回目 |
|---|---|---|
| DXR 分離＋分割送信 |238.57 (279.11) → 384.96 (467.66)|232.26 (350.00) → 358.88 (396.47)|
| Vulkan mask3＋分割送信 |282.03 (324.63) → 249.68 (285.35)|256.24 (292.02) → 235.78 (295.94)|

各API内で基準と最終PFM完全一致。2回目の10枚合計GPU時間はDXR 2395→3550 ms、Vulkan 2516→2383 ms。Vulkanでも最大値は2回目に悪化。外部負荷を固定しておらず、影統合と送信の寄与は分離できない。DXRは分割を常用せず、低負荷時一括に戻す追試で中央値299.83、最大415.23 ms、画像一致。高競合下の500 ms保証なし。

既存のnativeキャッシュ設定と RT_STUDIO_INDIRECT=1 で python experiments/renderer-performance/studio_shadow_auto.py vulkan out/interiors/studio/native.rt out/transport/policy を実行。dxr は --force-flow で表の分割試験。通常描画は変更なし。
分離/統合/統合/分離で既存の段境界時刻を深度別に合算。500 ms超や最終画像不一致を棄却し、両順で3%以上速い段だけ RT_STUDIO_LOCAL=maskN の下位ビットから統合。組合せも対照の前後で3%以上の改善を要求。DXRは候補なし、Vulkanは最初の2段で285.27/286.19対304.71 ms。別プロセス校正に各25.42/64.64秒を要し単発用途には不利。

RT_STUDIO_FLOW=1 は次のコマンドをGPU処理中に記録。フェンス完了までの経過時間を標本数で割り、予算超で半減、70%未満で倍増（1〜12）。開始前に最大8秒待ち、最終GPU使用率35%以上なら1標本で開始。DXRの自動試験はこの時だけ分割する。計測はGPU全体の混雑の兆候で、他プロセスの因果判定はできない。
[Laineら](https://research.nvidia.com/publication/2013-07_megakernels-considered-harmful-wavefront-path-tracing-gpus)と[PBRT](https://pbr-book.org/4ed/Wavefront_Rendering_on_GPUs/Path_Tracer_Implementation)の分離設計を比較基準とした。sub1 #22 の214〜217は同点の丸め、再判定、圧縮と集計の総費用を検討。64環で圧縮後も遅くなる例があり、段だけで決めず全体を再測定した。同点処理自体は移植対象外。218は予告段階で未検証。

## 影方式の校正履歴とDXR先行送信

上と同じRTX 4070 Ti、Release、JunkshopフルHD、静止、適応上限12 spp、深度4、常駐10枚。studio_shadow_auto.py を同じ引数・出力先で再実行すると、24時間以内の選定履歴を照合する。--refresh で再校正、--force-flow は履歴を使わず試験。GPU UUID・ドライバー・実行ファイル・シェーダー・シーンと参照OBJ/マップ・wfl・フレーム数・RT_ 設定・選定コードで区別する。複数GPUや取得失敗時は校正へ戻す。専用の出力先で直列実行すること。

候補の最終画像が基準と完全一致し、常駐合計も3%以上短縮した場合のみ新方式を保存する。それ以外は基準を保存。再利用時にも実際に描画し、最終PFMのSHA-256が異なるか平均が500 ms超なら再校正する。全フレームの画質や最悪遅延の保証はない。履歴ファイルは入力別で、期限切れファイルの自動清掃はしない。

sub1 #22 の218（6d529cd）は交互入力2件で8→2求解、独立系列では逆効果。入力単位で履歴を分ける発想を採用した。219（0f17214）の環別直流補正は方位依存の材質・遮蔽に対する不変性が示せず、光源変更による再利用には適用しない。220（1c0901c）の回転復元も固定の回転対称輸送が前提で、反射率1点の変更でも反例があり、Junkshopでは対象外。

DXRでは RT_STUDIO_FLOW=1 に RT_STUDIO_LOOKAHEAD=1 を加え、次バッチ送信後に前バッチのフェンスを待つ。同一キューで最大2バッチとし、記録メモリは最後まで保持する。分割送信の順序を通常・先行・先行・通常とした10枚合計は3767.72、3850.86、3640.33、3735.20 ms。最終PFMは全て同一。先行時でも待機回数は49回と25回に変動した。送信間隔だけでは遅延を説明できず、外部負荷と動的分割の影響は未分離。先行送信は任意試験に限定。

最終版の再試験ではDXRで校正42.88秒→照合1.143秒、Vulkanで31.99秒→1.088秒。候補と対照を含めた描画プロセスは各9→1回、6→1回。秒数は初回の常駐2試行と再利用時の本描画を除く。DXRのmask3は513.86/417.70対380.20 msで棄却。両APIとも分離一括を保存。常駐の中央値（最大）はDXR基準246.59 (318.75)→履歴246.26 (395.44) ms、Vulkan基準258.55 (365.52)→履歴257.71 (391.28) ms。各最終PFM一致。短縮は校正に限られ、最大時間は悪化。継続的な低遅延は未保証。

## 同時起動とバウンス別の影処理幅

RTX 4070 Ti、Release、Junkshop静止、1920×1080、適応上限12 spp、深度4、native hair、tree、常駐10枚のGPUタイムスタンプ。読み戻しは最後のみ。各API内の全試行で最終PFMがバイト一致。途中の画像は未比較。OIDNと表示変換は別。

RT_STUDIO_LOCAL=mask3:32 (DXR) または mask3:128 (Vulkan) で最初の2段の影を統合し残りの影だけ実行幅を変更する。mask3:lean は残りに専用カーネルを使う。studio_shadow_auto.py --separate 32 / 128 / lean で選定候補にできる。候補を固定した測定順は64、lean、幅変更、幅変更、lean、64。

| API | 低負荷64 中央値/最大 ms | 幅変更1 | 幅変更2 | lean中央値2回 |
|---|---|---|---|---|
|DXR|243.01/438.68|230.40/475.66|226.47/378.19|302.46、303.79|
|Vulkan|259.48/300.29|249.14/284.71|243.89/323.07|254.80、261.13|

初回64は開始前使用率86/100%で最大513.50/552.20 ms、各2/3枚が500 ms超。低負荷64は最終試行（9/8%）のみで、幅変更の開始前は8〜13%。外部負荷の固定はできずGPUエンジン別カウンターも取得できなかった。最大時間悪化を含み既定化しない。

同一GPUでDXRとVulkanのstudio_ab.pyを同時起動。64固定、使用率待ちは無効。両方の RT_STUDIO_GATE を同じ専用ファイル名にするとGPU実行プロセスを直列化する（studio_shadow_auto.py --gate でも指定可能、出力先は分ける）。90秒でタイムアウト。協調しない外部アプリには効かない。

|順番|DXR最大 ms|Vulkan最大 ms|500 ms超/20枚|2ジョブ完了秒|
|---|---:|---:|---:|---:|
|同時|1025.09|1396.25|17|21.53|
|直列|443.54|318.12|0|19.29|
|直列|416.85|305.86|0|16.97|
|同時|648.80|957.37|5|13.03|

後続の待ちは10.76/7.19秒。総完了時間の改善は不確定。試験的な校正では、従来の平均判定を最大時間判定に変更。最初の4試行中に500 ms超なら選定を延期し基準を描く。履歴の画像が一致して遅延した場合も、その画像を返して履歴だけ失効させる。

sub1 #22 の221〜224は回転・露光の対称性を要し静止一般材質には未適用。225では40系で部分解の追加費が逆効果、226では開口128方向で縮約が逆転。Junkshopの輸送を室単位に分離する根拠はなく、部分処理の節約を全体の速度で判定した。227は未検証。

## GPU送信区間だけの排他と最終表示

Windowsの同一セッション内のStudioローカル常駐実験。RT_STUDIO_SLICE=N（1〜64、studio_shadow_auto.py の --slice-frames N）を両ジョブに設定する。CPU準備と画像保存を並行させ、描画コマンドをN枚ごとにまとめ、同一の名前付きmutexを送信からフェンス完了まで保持する。先行するVulkan初期化等や他アプリは排他対象外。複数GPUでも同名なので単一GPU実験専用。従来のプロセス排他と併用せず、FLOW、PACEは無効にする。取得待ちはstudio_slice_wait_msで記録し、フレーム途中の交代待ちは境界タイムスタンプ差にも含むため加算しない。初回送信前の待ちを含む比較には2件完了までの壁時計を使う。

RT_STUDIO_FINAL_ONLY=1（--final-only）は全フレームで最終標本の統計更新を行い、最後にしか読み戻さない表示用バッファの生成だけを省く。10枚で更新と表示の計20 dispatchが11になり、1920×1080で表示計算を18,662,400画素分省く。光路の標本上限は変えない。途中画像を表示する用途には使えない。

RTX 4070 Ti、Release、Junkshop、静止、1920×1080、適応上限12 spp、深度4、native、tree、LUT、間接光フィルタ、常駐10枚。studio_ab.py のDXRとVulkanを同時起動、使用率待ちなし、同一キャッシュ、最終PFMのみ回収。先行試験で64スレッドの2枚交代は2件完了15.88/14.59秒、1回の排他待ち最大850 ms。途中待ち込みで500 ms超は11/40、最長1258 ms。従来のプロセス排他22.26/17.65秒、0/40。10枚一括でも外部負荷等の変動で最大639 msだった。細分化を既定にしない。

sub1 #22 研究227〜229を確認。未知数削減だけでは準備費込みで逆転し、同側帰還を無視する場合は反例がある。室の独立集合消去は動的光路を持つJunkshopに直接適用せず、次段の入力に残る統計量と最終出力だけに必要な表示計算を区別した。

最終版の同時起動比較。従来は両方 RT_STUDIO_GATE=out/studio-gpu.lock、LOCAL=64。変更版はその変数を解除し、RT_STUDIO_SLICE=10、RT_STUDIO_FINAL_ONLY=1、RT_STUDIO_LOCAL=mask3:32 (DXR) / mask3:128 (Vulkan)。全ジョブ RT_STUDIO_FRAMES=10、RT_STUDIO_INDIRECT=1、--spp 12 --selectors tree。両者でキャッシュを温め、基準→変更→変更→基準の順。単位は完了と後続の排他待ちが秒、GPU中央値/最大がms。完了時間にはプロセス起動、読み込み、最後のPFMとプレビュー保存を含む。比較用OIDNとBlender表示変換は後処理。

|順序|2件完了|後続待ち|DXR|Vulkan|
|---|---:|---:|---|---|
|従来|16.92|7.29|259.4/396.4|274.9/337.1|
|変更|12.95|2.14|240.5/410.5|251.7/288.3|
|変更|12.07|0.86|229.3/256.3|230.5/261.6|
|従来|17.36|7.59|246.8/425.4|269.9/299.2|

後続は全てVulkan。この比較では両方式とも500 ms超過0/40。2件の平均完了時間は17.14→12.51秒（27.0%短縮）。同時に複数設定を変えているため表示省略だけの効果には帰属できない。途中の表示画像を使う処理には無効化する。外部競合と同時常駐に伴うメモリ圧迫には注意。短い試行での値で保証ではない。
単独試験では排他を外し、同じ順序で各方式20枚を集計。DXRの中央値243.82→226.26 ms、最大410.90→415.10 ms。Vulkanの中央値259.14→239.03 ms、最大393.05→359.38 ms。両APIで単独・同時とも最終PFMが各基準と一致。各フレームの画質や独立した12 spp単発描画の時間は未検証。

## 独立12 sppと外部負荷

Windows、RTX 4070 Ti、Release、Junkshop 1920×1080、適応上限12 spp、深度4、seed 42、native hair、LUT、tree、間接光フィルタ。毎回新しいプロセスを起動し、シーンとBLASのキャッシュを使用。フレーム履歴なし。studio_ab.py dxr out/interiors/studio/native.rt out/transport/shot --junkshop-shot で1枚（または vulkan）。基準は64スレッド分離一括。変更はDXR mask3:32、Vulkan mask7:32 と RT_STUDIO_FLOW=auto。これはJunkshop用の選択肢で他シーンの既定設定は維持する。

単一NVIDIA GPUではコマンド記録前に任意のNVMLを一度照会。負荷45%未満・取得失敗は一括、45〜79%は6、80%以上は4標本単位から開始する。次バッチをCPUで先行記録するため、完了フィードバックは記録済みの分には遡及しない。最初のフェンスは準備も含むため自動モードでは幅の更新に使わない。12 sppでは最初の幅でほぼ分割が決まる。使用率は直近のGPU全体の忙しさで、外部負荷率や利用可能演算能力そのものではない。プロセス排他と低負荷待ちは測定時に解除。

再現用にリポジトリ直下で以下を実行。既存の RT_STUDIO_CACHE / STREAM / SNAPSHOT は同じ場所に設定。--duty 0 は追加負荷なし。85は別プロセスでCuPyの2048角FP32行列積8回と同期を反復し、ホストの仕事と同期時間の比を85%に制御する。60秒の上限あり。実アプリの特定の操作を再現するものではない。

```powershell
python experiments/renderer-performance/studio_contention.py out/interiors/studio/native.rt out/transport/contention --duty 85
python experiments/renderer-performance/studio_contention.py out/interiors/studio/native.rt out/transport/contention --duty 0
```

研究234の部分木キャッシュも評価回数減だけでは実時間で逆転した。233では未処理の室を状態キーから落とすと誤る反例。単発実験は照明や標本の状態統合をしない。sub1 #22 研究230〜232は森DPの状態削減と探索費の逆転を確認。室接続グラフを前提とするためJunkshopには直接適用せず、候補の全探索を毎回課さない方針。初期案で初回フェンスから分割幅を減らすと、Vulkanで4→2→1まで細分化。高負荷の変更版はDXR 484/417 ms、Vulkan 512/573 ms。外部負荷変動を含み、分割数だけの影響は未分離。

両APIの最終設定の比較。GPUタイムスタンプ ms、試行順は基準→変更→変更→基準。平均差は観測値。記録直前のNVML使用率は変更版で追加負荷なし6〜41%、負荷あり79〜82%。分割しない条件では全12標本を一括。高負荷の初期幅はDXR 6/4、Vulkan 4/4。

|API|追加負荷|基準2回|変更2回|平均短縮|
|---|---|---|---|---|
|DXR|なし|422.91 / 271.49|258.25 / 377.17|8.5%|
|Vulkan|なし|295.68 / 303.89|280.52 / 282.27|6.1%|
|DXR|85|503.69 / 505.63|485.35 / 477.35|4.6%|
|Vulkan|85|578.27 / 589.16|560.73 / 577.97|2.5%|

APIごとに8枚のPFMのSHA-256一致。独立した試行で乱数は固定し標本数を減らしていない。起動・準備・読戻し・プレビュー保存込みのdraw_secondsは7.68〜10.93秒（別工程のOIDN・表示変換を除く）。500 msはGPU時間のみの目標でVulkanは負荷時2/2超過。DXRでも試行数が少なくばらつきが大きい。負荷中の処理量やシェーダー構成が異なるため、分割単独の高速化は主張できない。

Vulkanの追加試験では負荷85、mask7:32 一括 527.53/565.37 ms、mask3:128 自動分割 534.63/536.05 ms、inline 一括 502.96/504.45 ms。順序は ABC CBA。いずれも最終PFM一致。最も短かった inline を高負荷時の候補にして --api vulkan で再比較した。起動前の使用率85/86%で inline に切り替えたが、基準586.24/581.39 msに対し578.71/574.99 msと短縮幅を再現できず、切替を見送った。自動モードはJunkshop向けの明示指定時のみ。

### 候補の境界判定と継続履歴の圧縮

バックログ1・2。RTX 4070 Ti、Release、Junkshop normal.rt、1920×1080。
Studio常駐、NATIVE・LUT・INDIRECT・GLASS・NORMAL有効、12 spp上限の単発。
条件ごとに別プロセスで画像を1回保存後、読み戻しなし7回のGPU時間中央値。
初期化・保存・カメラ復帰検査は時間外。各APIの従来48 spp画像を参照した
線形RGB RMSE（OIDN前）。左下は幅1〜24%、高さ59〜98%の範囲。
両APIで基準は前版と全画素一致。全条件でカメラ回転後に元の視点の画像が再現した。

|方式|DXR ms|全画面|左下|Vulkan ms|全画面|左下|
|---|---:|---:|---:|---:|---:|---:|
|基準|391.09|.065016|.013691|282.60|.064968|.013691|
|Area 従来|397.01|.066372|.013813|285.10|.066313|.013813|
|Area guard|403.84|.065483|.013734|284.74|.065412|.013734|
|EARS 従来|554.41|.065035|.013693|275.04|.064961|.013693|
|EARS compact|388.19|.065034|.013693|277.08|.064959|.013693|
|guard + compact|387.51|.065472|.013736|276.10|.065381|.013736|

RT_STUDIO_AREA=guard は最初の交差が両方有効、深度差が近い側の2%未満、
法線内積が0.94超で焦点面をまたがない組に限定。重みの上乗せも最大0.5から
0.125に抑えた。2要因の個別寄与は未分離。前景の悪化は縮小したが残るため既定化しない。
初回の交差だけでは別の瞳位置からの可視性を保証できない。

RT_STUDIO_EARS=compact は観測機会数・継続探索数・ceil(256p)−1を各8ビットに
収め、24ビット整数をfloatで保持。抽選と逆確率補正には同じ丸め後のpを使う。
途中のRGBは輝度に縮約し、EARSの追加領域は63.28→31.64 MiB（配列の計算値）。
DXR逆順の中央値はcompact 373.89、従来373.38、基準393.66 ms。初回の554 msは
再現せず原因未確定。圧縮自体の高速化は確認できず、省メモリ用の実験に留める。
固定乱数での再測定なので、独立試行の分散×時間、等時間・等画質の優劣は未確定。

再現はリポジトリ直下で以下を実行。参照ディレクトリには各APIの
base-{api}.pfm と ref-{api}.pfm を置く。

    python experiments/renderer-performance/studio_replay.py out/interiors/studio/normal.rt out/normal out/backlog
    python experiments/renderer-performance/studio_replay.py out/interiors/studio/normal.rt out/normal out/backlog --api dxr --modes compact ears base

sub1 250・251は反射環の段別合流で幅8は逆転せず。252は材質固定時の光源変更に
対する線形応答の保存。単発のカメラ候補と継続判定には対応する反復構造がない。
本体Issue #84は再接続の項目で扱う。

### 拡散面の記録と方向微分

バックログ3・4。前節と同一条件、別ビルド内で基準も再測定。
RT_STUDIO_SURFACE=1 は初めの4標本すべてが同じプリミティブで法線と位置が近い
拡散面に限り、重心、法線、間接光の合計を反射率の合計で割った値を保存する。
セル幅1/48のワールド座標とプリミティブIDをハッシュし、競合時は最大画素番号を採用。
第5標本から実距離0.018以内・法線内積0.995以上かつ同じプリミティブなら二次以降を置換。
毎回の一次交差、材質と直接光は保持する。単発内で作り直す疎な表面サンプルで、
Lumenのカード生成、画面外更新、時系列の保持は含まない。反射率と影が相関する場合や
細い遮蔽物をまたぐ場合に偏る。4枚のfloat4を追加（126.56 MiB、DXRは別に索引約15.82 MiB）。

gradient は隣の記録と同一面上で差分を取り、2点間への射影に沿って一次補間する。
線分から0.006超、輝度分布の不一致（RGB距離 > 0.015 + 0.35×基準RGB長）、
法線不一致などは通常追跡へ戻す。全接平面や法線回転の勾配は未実装。
棄却と補間それぞれの効果は未分離。診断はstats、gradient-statsで別走。
分母は4標本後の対象拡散面への照会回数であり、全レイ数ではない。

|API・方式|GPU中央値 ms|全画面RMSE|接触部RMSE|再利用/照会|補間係数が正|
|---|---:|---:|---:|---:|---:|
|DXR 基準|391.59|.065016|.023643|—|—|
|DXR 表面|383.34|.067181|.023745|2256930/7231913|0|
|DXR 勾配|403.17|.065040|.023643|106969/7196358|67159|
|Vulkan 基準|301.48|.064968|.023646|—|—|
|Vulkan 表面|290.15|.067071|.023747|2259181/7228977|0|
|Vulkan 勾配|299.73|.064992|.023646|107024/7193482|67151|

キャッシュ作成・検索込み。左下ロボットの床接触部（幅4〜22%、高さ89〜96%）で
勾配版は両APIとも206955回中13回しか再利用せず、基準に近い結果の主因は棄却。
全画面の基準12 sppに対する最大正差はDXRで6.62→0.52、Vulkanで6.61→0.52。
光漏れと標本ノイズの内訳は特定できず、遮蔽の保証はない。表面版の2〜4%短縮は
画質低下を伴う。同一画質での採用は見送り。勾配版も速度の利点は確認できない。
sub1 253・254は光源応答列のオンデマンド生成と先読み。需要反転で悪化する例もあり、
光源を固定した単発の表面記録では呼出の先読みを行わない。

    python experiments/renderer-performance/studio_replay.py out/interiors/studio/normal.rt out/normal out/surfaces --modes base surface gradient surface-stats gradient-stats

### 光源木を使った継続経路の重み窓

バックログ5。既存の[CPU版](guided-roulette.md)の全光源ループを避け、
RT_STUDIO_WINDOW=1 でLight Tree根の子2個のスコア和 G を重要度の代理とした。
17光源なら評価項数は17から2へ。内部ノードの中心・半径・集約光束は個々の光源と
同値ではなく、遮蔽・多重反射も予測しない。随伴方程式の求解と上側の分裂は未実装。
第2交差の拡散経路に限定し、継続確率は max(β) × 8 × (0.5 + G/(1+G)) を
[0.5,1]に制限して1/256単位に切り上げ、生存時は同じ確率で割る。
直接光は変更しない。独立一様乱数の下で継続項の条件付き平均を保存するが、
適応停止とデノイズを含む最終画像の不偏性は保証しない。

前節同条件。別走のstatsは対象/確率1未満/打ち切り。時間は基準→窓の順に記載。
末尾誤差は画素ごとの最大絶対チャンネル差の99.99百分位（48 spp参照）。

|API|通常順7回 ms|逆順9回 ms|対象/抽選対象/打ち切り|RMSE|末尾誤差|
|---|---:|---:|---:|---:|---:|
|DXR|389.47→481.06|403.04→403.11|6858952/2650033/931398|.065016→.065029|1.92574→1.92256|
|Vulkan|300.57→293.18|292.98→288.55|6857441/2649436/931208|.064968→.064981|1.91068→1.90862|

最大誤差は各APIで23.77、23.76のまま。対象の約13.6%を打ち切ったが、
DXRは初回途中で391→489 msと振れ、逆順では差がほぼない。
Vulkanは1.51〜2.46%短縮、接触部RMSEは.023646→.023755。画質同等とは断定せず実験用。
同一乱数列のみ。負荷変動の原因と独立乱数での希少経路の分散は未確定。

    python experiments/renderer-performance/studio_replay.py out/interiors/studio/normal.rt out/normal out/window --modes base window window-stats
    python experiments/renderer-performance/studio_replay.py out/interiors/studio/normal.rt out/normal out/window --modes window base --repeat 9

### 相互近傍での再接続

バックログ6、Issue #84。RT_STUDIO_PAIR=fixed は従来の横隣、mutual は標本5・7・9・11で
横、縦、1列ずらした横、1行ずらした縦の順に、対称な1対1の候補ペアを作る。
境界外は通常追跡。材質・距離・法線・面積PDFの互換性検査と遮蔽再検査は共通。
適応停止・棄却後の相互成立は保証しない。複製数マップや完全な経路MISは未実装。

Junkshop native.rt、RTX 4070 Ti、FHD、seed 42、12 spp上限、深度4。
研究シェーダーに合わせて全条件とも粗面ガラスと間接フィルタを外し、参照も同条件の
再利用なし48 sppで作り直した。他節と絶対誤差を直接比較しない。
GPU時間は常駐7回の中央値。診断は fixed-stats と mutual-stats を別走し、
抽選後の遮蔽検査と通過数だけを数えた。

|API・候補|GPU ms|線形RMSE|成功/検査|
|---|---:|---:|---:|
|DXR なし|381.77|.08025263|—|
|DXR 横固定|418.80|.08025195|13093/13194|
|DXR 相互|417.53|.08025071|12969/13077|
|Vulkan なし|286.96|.08029396|—|
|Vulkan 横固定|313.58|.08029325|13088/13189|
|Vulkan 相互|310.05|.08029205|12964/13072|

固定版から両APIとも成功124件減。相互版は無効時に比べてDXRで9.4%、Vulkanで8.0%遅い。
追加17面はFHDで約537.9 MiB、診断時はさらに31.64 MiB。誤差改善は小さく採用見送り。
視点復帰時の一致を確認。動的な遮蔽解除、独立シードでの差の信頼性は未検証。

    python experiments/renderer-performance/studio_replay.py out/interiors/studio/native.rt out/normal out/pair --pairs

### 撮像位置をずらした勾配復元

バックログ7。normal.rt、RTX 4070 Ti、1920×1080、深度4、seed 42。
RT_STUDIO_SHIFT=center,x,y はレンズ・光源・材質の乱数を元画素に固定し、
撮像座標だけ右または下へ1画素移す。各光路を追い直し、差分に使えない最終列と行は除外。
パス頂点を移す写像や経路MISは未実装。通常の最終フィルタを全条件で外し、適応標本の
生平均を使う。各APIの48 spp上限を参照。通常のフィルタ込みの節とはRMSEを比較できない。

画素に位置合わせした3画像の平均 b と、元画素で取った2方向の差分 g から
λ‖u−b‖² + ‖Du−g‖² を最小化。境界外との辺は含めない。CPUは直交DCTで解き、
CUDAは初期値を中心画像としたJacobi反復。1行・1列・奇数寸法の一致テスト、
19×21の乱数入力でCPUとCUDA（λ=1、64回）の最大差3.58e-7を確認。
以下λ=1、24回、GPU時間は各5回の中央値を合計した概算。CUDAは転送・初回コンパイルを除く。
境界は参照画像で横方向RGB最大差が上位5%の左画素。境界RMSEはCPU解、全画面はCUDA解。

|API・各方向の上限|通常12 spp ms|3描画 + CUDA ms|通常RMSE|復元RMSE|通常→復元の境界RMSE|
|---|---:|---:|---:|---:|---:|
|DXR 4|396.08|402.01 + 4.46|.24954|.19053|1.06245→.70222|
|Vulkan 4|293.33|318.69 + 4.17|.24612|.19008|1.04634→.69991|
|DXR 3|538.44|450.19 + 6.71|.24954|.20597|1.06245→.75811|
|Vulkan 3|295.93|248.99 + 4.72|.24612|.20554|1.04634→.75616|

3×3 sppを位置合わせして平均するだけではDXR .25460、Vulkan .25428。
復元により改善した一方、約1.67%の成分が負。CPU解を0以上に制限すると.19658/.19612だが、
上表には補正を入れない。λ=0.1、4も比較し、この条件では1が最小誤差。
DXRは基準自体が大きく変動し、456.90 msは別走の通常396.08 msを超える。
Vulkanは保存を含む3回の呼出だけで600.70 ms（通常428.17 ms）。現状は各方向別プロセスで、
PFMからCUDAへ再転送するため本体の既定採用は保留。GPU内で3面を保持する方式、
独立シード、高標本参照、現行の最終フィルタと併用した比較が必要。

sub1 255〜258の先読み停止・方策混合は反復需要とキャッシュの継承が前提で、
撮像位置を3回だけ変える本試験に同じ費用保証は適用できない。

    python experiments/renderer-performance/studio_gradient.py out/interiors/studio/normal.rt out/gradient/film.pfm --cuda
    python experiments/renderer-performance/studio_gradient.py out/interiors/studio/normal.rt out/gradient/film.pfm --cuda --shift-spp 3

## Junkshopの文字盤と固定キューのCPU費用

Blender 5.0.1でベンチマーク版main.blendの中央を調べた。Cristalの前後に続いてWeigthに当たる。BaseLowPoly_Pesa_BaseColor.pngは2048角でTOLEDOの印字を含む。煙のボリュームは見つからず追加していない。

RT_STUDIO_JUNKSHOP=1 は同じ配置のJunkshop限定。RGB8とガラスを有効にして使う。ワールド座標で文字盤とカバーを限定し、印刷面を拡散寄りにし、元のテクスチャのコントラストと発光項を使った補助光を加え、カバーの粗さを制限する。物理的なCycles再現ではなく見やすさ優先の演出。針による遮蔽は残る。別シーンや座標変更には使わない。

    python experiments/renderer-performance/studio_dial.py out/interiors/studio/normal.rt out/dialpair --api vulkan --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe

RTX 4070 Ti、Release、1920×1080、適応上限12 spp、既存512角、常駐trace各3回。Vulkan基準271.84/272.98/273.55 ms、補正272.25/275.57/272.40 ms。別走DXR中央値367.96→372.53 ms。高速化とは判定しない。OIDN 2.5.1 CUDAはVulkan補正画像で各5回、High/Balanced/Fastの内部時間中央値26.58/22.01/22.22 ms。Highに対する線形RGB RMSEは0.000990/0.007180。真値比較ではない。外部プロセス起動、転送や保存を含む時間とは区別する。

blender_geometry.py の --studio-detail Weigth で該当材質だけ2048角にできる。原寸化だけでは文字は不鮮明。DXRは最大寸法に全層を合わせるため圧縮時でも4096角アトラスで2240 MiB、標準では140 MiB。原寸化は既定にしない。

固定キュー指定時は未使用の候補照合を省いた。normal.rtのprofile単体3回の中央値はDXR 1.149秒、Vulkan 1.155秒で、プロセス起動とハッシュを含む。常駐フレームには影響しない。DXR圧縮Studioはlevel 0しか参照しないため下位ミップ作成を省き、同寸法RGB8は直接量子化。標準配列195887104→146800640バイト。補正なしDXRの保存PFMは変更前とバイト一致。常駐中央値367.96→364.54 msは参考値。初期化と常駐の双方を独立して測る。sub1の596286f2は端点求積の研究で、この比較への直接の移植はしていない。
