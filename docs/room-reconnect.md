# #84 間接光経路の再接続とFootprint判定

[前のDI試験](restir-pairs.md)に続く、DXRとVulkanの共通実験。[ReSTIR PT Enhanced](https://research.nvidia.com/labs/rtr/publication/lin2026restirptenhanced/)の再接続条件を研究するための独自の面積近似であり、論文実装の再現や不偏性の保証は含まない。

## 変更点

既存の --compact-gi --previous-camera は前のカメラからの交点、次の拡散頂点、FP16の表面記録と重みを保持する。現交点を前の画面へ投影し、対応画素とその横隣から代表経路を取り出す。面ID、距離、法線、幾何項の比と支持条件を検査し、反射率・密度の補正後に新しい線分の可視性を追跡する。前視点は起動ごとにGPU内で再構築する。

- base は --band-shadow、間接光の履歴なし。
- reuse は既存の再接続。新たなカメラからの距離と角度による比を0.8〜1.25に制限。
- foot は --footprint-gi。拡散→拡散で受光点の画素面積 A ≈ 距離² × (2 scale / 幅)² / |視線と法線の余弦| を計算する。旧・新の各線分の長さ r に対し、余弦重点分布の1方向が覆う面積 B ≈ π r² / (N cos受光 |cos再接続|) を推定。A が両方の B 以下、かつ受光点の変位²が A 以下の時だけ既存の再接続へ渡す。視線余弦0.1未満、投影余弦積0.02未満は棄却する。画面周辺の歪みや異方的な楕円は未考慮。光沢・デルタ経路は既存規則を維持する。
- early は --early-footprint-gi。foot に加え、再接続した候補質量が正で新規観測が4件以上、低輝度・低分散のとき偶数パスで履歴を早く使えるようにする。履歴を独立観測として分散推定に足さない。既存の履歴判定も残る。追加の履歴バッファは不要。

## 条件

RTX 4070 Ti、Windows Release。out/interiors の Bathroom と Kitchen の .rt 変換版。フルHD、ピンホール、静的形状。前視点は現在の視点・注視点のXをともに0.008引いたもの。現在の視点は固定。前視点の情報をGPU内で使う実験で、連続移動のfps測定ではない。

各方式12パス上限、適応誤差0.005、既存デノイズ込み。DXRは2 spp/パス・深度4、Vulkanは面光源2、間接2サンプル・3バウンス。API間の速度比は比較しない。各APIの参照は履歴とフィルタを切った48パス平均。DXRは別seed、Vulkanは系列が重なる。参照も有限サンプル。線形RGBのMSEと SMAPE = mean(2|x−r|/(|x|+|r|+0.01))、符号付き平均差を記録。固定時間比較ではない。

GPU時間は各実行ファイルの gpu_dispatch_ms / workload_ms（当該出力の描画、前視点生成を使う場合はその処理込み）。プロセス時間はロード、初期化、構築、最終転送とファイル出力込み。画像読み戻しは各起動33,177,600バイト。各条件を順・逆で計2回起動して平均。[各起動の記録](measurements/room-reconnect.json)。

|室内・API|方式|GPU ms|プロセス ms|MSE|SMAPE|平均差|
|---|---|---:|---:|---:|---:|---:|
|bathroom-dxr|base|223.54|1628.41|0.522990|0.410083|-0.063836|
|bathroom-dxr|reuse|249.21|1717.03|0.524573|0.440996|-0.068882|
|bathroom-dxr|foot|257.92|1745.42|0.524575|0.441143|-0.068889|
|bathroom-dxr|early|249.48|1698.94|0.525611|0.451536|-0.072606|
|bathroom-vulkan|base|1434.07|4099.98|0.400048|0.374199|-0.113680|
|bathroom-vulkan|reuse|1165.47|4120.12|0.430311|0.430317|-0.138180|
|bathroom-vulkan|foot|1174.18|3274.74|0.430318|0.430740|-0.138207|
|bathroom-vulkan|early|1153.97|3235.07|0.442191|0.445944|-0.147793|
|kitchen-dxr|base|236.06|2749.69|0.038762|0.401830|-0.028667|
|kitchen-dxr|reuse|250.45|2782.92|0.039513|0.440983|-0.033852|
|kitchen-dxr|foot|254.79|2741.05|0.039517|0.441345|-0.033871|
|kitchen-dxr|early|245.26|2760.47|0.040655|0.486234|-0.041477|
|kitchen-vulkan|base|1565.98|7417.86|0.115192|0.141499|-0.015507|
|kitchen-vulkan|reuse|1257.46|7534.04|0.115602|0.150007|-0.019892|
|kitchen-vulkan|foot|1112.79|5989.66|0.115604|0.150049|-0.019906|
|kitchen-vulkan|early|1378.44|6348.26|0.115715|0.156267|-0.020941|

## 判断と限界

新規のFootprint判定だけでは既存再利用から一貫した誤差低減を得られなかった。履歴の濃度に依存する近似で、実測では早期再利用で暗い方向の誤差が拡大した。既定は変更しない。Vulkanのcompact GIは画面内の既存の再利用設定も伴う。baseとの比較ではこれらの効果が混ざるため、追加判定の効果はreuseとfootで見る。固定時間・独立試行でのバイアス、再接続レイ単独の時間、1/4 sppでの時間方向と空間方向の分離、動的遮蔽解除・鏡面の残像、duplication map、統合DI/GI、一般PTのMISは未検証。

[研究130](https://github.com/lagmajin/rendering-research-sub1/tree/1e8ada3/experiments/rendering/130-replay-residual)、proof 54、sampling 54とIssue 22の131予告を確認。両方式のGPU区間を直接測り、非同期のCPU時間との差から未計時カーネルの実行費を推定していない。作業先#85のCPU BVH8提案は別課題。

## 再現

DXRのrt_dxrとVulkanのrt_nri_vk_gbuffer_probe、関連シェーダーを build-hybrid-preview-dxr と build-hybrid-preview-vulkan でReleaseビルド。各室の変換済みシーンを out/interiors/部屋名/部屋名.rt に配置し、ルートから python experiments/renderer-performance/room_reconnect.py を実行。out/transport/room-comparison.html で左右を切り替えられる。表示は共通の x/(1+x) とsRGB変換。画像・シーンはリポジトリに含めない。
