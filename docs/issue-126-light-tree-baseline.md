# #126 Kitchenの既存光源選択の基準測定

RTX 4070 Ti、driver 621.47、DXR Release、Kitchen small.rt 320×180、32 spp、depth 6。GPU常駐17回の先頭2回を除外し、3 seedごとに一様選択と既存Light TreeをABBAまたはBAABの順でそれぞれ2起動。起動ごとのGPU dispatch中央値の中央値は一様10.3793 ms、Light Tree 10.9471 ms。AS構築の中央値はそれぞれ16.3415 msと15.3769 msで、初期化や転送はdispatch時間に含まない。各seed・方式内の2出力のSHA256は一致した。方式間は乱数から異なる標本を選ぶため一致を要求していない。

生データは [JSONL](measurements/kitchen-light-126.jsonl)、実行スクリプトは experiments/renderer-performance/kitchen_light_compare.py。これは既存機能の基準測定で、Issueで提案された学習型カットは未実装。画像誤差、高サンプル参照、Vulkan、光源数を増やした場面は未測定。Light Treeを一律に遅いと結論しない。

## 選択PDFと逆引きのCPU試作

既存の二分光源木に、各葉の非負の観測値と正の事前値を加えて親へ合算する独立試作を追加。両方向の木の歩行が同じ条件付き確率を使う。実測照明寄与の収集や適応カットではなく、光源出力を仮の観測値として用いた。Kitchen small.rtの4灯とmany_lights.rtの36灯で確率の総和が1になり、65536点の抽選について逆引きPDFと一致した。`rt_learned_light_cut` Releaseを各sceneへのパス付きで実行。GPU統合、画質・速度の比較、照明やカメラの変化への更新は未実装。既存レンダラーの設定は変更していない。

## 可視性を含むパイロットと枝の試作

独立したCPU試作で8画素間隔のカメラレイから受光面を選び、各光源の中心に向けた可視性、受光面と光源の余弦、逆二乗、出力を掛けた非負の代理値を集める。光源面全体の積分、BRDF、間接光、位置ごとの分布は含まない。正の事前値で未観測光源の確率も残す。葉の観測値の最小と最大の比が閾値以上の部分木では一様に葉を選び、選択と逆引きに同じ確率を使う。

Kitchen small.rtで880受光面、480可視候補、学習16.31 msの一回測定。0、0.5、0.9、1の閾値で確率和と65536回の選択PDF・逆引きPDFが一致。36灯のmany_lightsでも同じ検査を通過。光源中心だけを調べるため部分遮蔽を学習できず、既定レンダラーやGPUには未接続。描画速度・画質への効果は未測定。

## 既存方式の高サンプル画像との比較

RTX 4070 Ti、DXR、320×180、depth 6、compact mesh。tree・256 spp・seed 871を参照として別途描画し、一様選択とtreeの32 spp、各3 seedを比較。いずれも同じジオメトリとカメラ。線形RGBの全画素MSEは一様0.09269、0.08054、0.08165、tree 0.07856、0.05570、0.05804。参照にもサンプリングノイズがあり真値との誤差ではない。32 spp常駐GPU時間中央値は各起動の7測定から一様9.273、9.490、10.963 ms、tree 11.891、11.277、10.611 ms。初期化・読み戻しは含まない。平均差と最大差、各測定値は [JSONL](measurements/kitchen-light-quality-126.jsonl)。画像はローカル out/kitchen-ref126.pfm と out/k126-方式-seed.pfm。再集計は experiments/renderer-performance/kitchen_light_quality.py。候補の実行には --no-stats --resident 9 --light-sampling 方式 を指定した。

これは既存方式の評価で、学習型カットの描画、Vulkan、等時間比較は未実施。速度のばらつきがあるため1回の差を一般化しない。

## DXR 画面単位パイロットの試作

--light-sampling learned は8画素間隔のカメラ可視点から光源中心への遮蔽、余弦と逆二乗を用いた代理寄与をCPUで求め、正の事前値とともに光源木に保存。観測の最小値が最大値の80%以上の部分木を均等選択し、逆評価も同じ密度を使う。光源面の積分、BRDF、間接光と空間分割された学習は含まず論文方式の完全再現ではない。画像は32 spp、3 seed、depth 6、320×180、RTX 4070 Tiで測定。独立256 spp参照に対する線形RGB MSEは0.10438、0.07510、0.07874、各7回の常駐dispatch中央値は11.2794、9.85088、11.1329 ms。初期化と学習はdispatchに含まない。既存treeのMSEは0.07856、0.05570、0.05804で、この条件では試作を既定採用しない。[生データ](measurements/kitchen-learned-cut-126.jsonl)。実際のGPUカット発生率と逆PDFの独立検算、Vulkan、照明変化と高品質参照への収束は未検証。

## Vulkan上の4灯PDF検査

RTX 4070 Ti、621.47、Vulkan compute、65536点。KitchenのCPUパイロット値440.593、13.6043、6.8576、5.78514を固定の2分木に入力。選択PDFと選択IDからの逆PDFのFP32ビット列が全件一致、4灯の頻度もPDFと2/65536以内で一致。子の2値が近いとき一様化する条件は4874回（7.44%）成立。4値すべて1の別試験では65536回成立、各灯16384回。2条件で確率和1、検査エラー0。

固定木の独立compute試験であり、Kitchenの実際の光源木の並び、GPUレンダラーへの統合、DXR版の逆PDFや発生率を検証した結果ではない。実行は `dxc -spirv -T cs_6_0 -E main experiments/renderer-performance/vk_light_cut.hlsl -Fo out/vk-light-cut.spv` 後、Releaseの `rt_vk_light_cut` にSPIR-Vと4つの正の値を渡す。

## Vulkanの既存MIS方式の切り分け

`RT_TRANSPORT_POLICY` では光源を確率qで1灯選び、各光源の直接光項を通常の光源点PDFとBSDF PDFでMIS重み付けした後に1/qを掛ける。BSDF側は同じ光源点PDFを用いる。各光源の和を光源選択で確率的に推定する構成で、期待値の式では q × (直接光項/q) とBSDF項の各光源別MIS重みが相補になる。`tests/light_selection_mis_identity.py` は正のqと有限のPDFについて離散的な恒等式を検査する。

光源選択確率を両方のMIS重みに含める混合分布として書き換える場合、直接光側の正規化とBSDF側の逆PDFを同時に変更する必要がある。現在のテストはGPUシェーダー、非一様光源面、ゼロPDF、遮蔽、時間方向の学習との独立性を検証しない。Vulkanの学習型選択とKitchen実測は未実装。

## Vulkan実レンダラーへの実験統合

RT_TRANSPORT_POLICY と RT_LEARNED_LIGHT_TREE を指定してシェーダーをコンパイルすると、Specialization ID 122 を認識したホストがCPU側で8画素間隔の可視面から光源中心への可視性付き代理寄与を学習し、正の事前値を加えた二分木を光源バッファ末尾へ追加する。二次レイの直接光だけを選択確率で補正する。既存の光源別MISを使うため、BSDF側を混合PDF形式に変更していない。内部の最小・最大重みが0.8以上であれば部分木を一様抽選。面全体の遮蔽、BRDF、空間別学習は含まず、論文方式の完全再現ではない。8灯以下の静的表面シーンに限定した実験オプション。

RTX 4070 Ti、driver 621.47、Kitchen 320×180、Vulkan full-ray、MIS、2バウンス。area samples 4・indirect samples 4の各1回を、同じVulkanの64・64参照と比較。線形RGB MSEは既存policy 0.38629、学習型 918.18、最大絶対差は140.26と7528.63。GPU workload時間は3.498 msと3.051 ms、CPU準備は3150 msと3907 ms、学習自体は17.02 ms。参照もノイズがあり、実測は1回で等時間比較ではない。深刻な外れ値があるため既定採用しない。

RT_LEARNED_CUT_AUDITも指定した診断シェーダーで各画素の抽選・カット・逆PDF差を出力。423603抽選、カット0、逆PDF絶対差1e-6超0。1画面の検査であり他の光源配置や確率の極端な場合を保証しない。通常の画像には診断処理を入れていない。

`glslangValidator -V --target-env vulkan1.2 -S comp -DRT_TRANSPORT_POLICY=1 -DRT_LEARNED_LIGHT_TREE=1 shaders/nri_hybrid_direct_shadow.comp -o learned.spv` で作成し、rt_nri_vk_gbuffer_probeの --direct-shadow に渡す。Kitchenでは --position-mode ray-plane --allow-ambiguous-edges --no-visibility --direct-mode full-ray --mis を使用。光源更新、独立seed、等時間・追加画質測定は未検証。

## 高輝度画素の影響

同じPFMを `python experiments/renderer-performance/light_error_regions.py out/vk-ref126.pfm out/vk-policy126-b.pfm out/vk-learned126-b.pfm` で画素ごとに再集計。最大誤差はいずれも画像左上原点の(10,107)。参照RGBは約(16391,15694,15398)、既存policyは(16532,15828,15530)、学習版は(23920,22902,22470)。この1画素を除いた線形RGB MSEは既存0.06765、学習版0.03417。最大画素の除外は原因調査用で、画像全体の品質評価を置き換えない。参照側も有限サンプルであり、単一の巨大な値が正しい放射輝度かは未確定。

## 外れ値の標本数・確率下限による切り分け

同じVulkan Kitchen・320×180・RTX 4070 Ti、各1回。光源選択木の分岐確率下限を既定0.05から実験的に0.25へ変更可能にし、面光源点数と間接経路数をそれぞれ4または16で比較。既存policy、学習版0.05、学習版0.25の全画面MSEは、4×4で0.386、918.18、7688.85。16×16では3039.77、2003.29、3574.09。独立64×64参照に対する単一実行で、参照自体のノイズを含む。

最大誤差画素は全6件で(10,107)。学習版でarea 4 / indirect 64ではRGB約(11436,10949,10743)、area 64 / indirect 4では(23994,22975,22543)。4/4は(23920,22902,22470)、参照は(16391,15694,15398)。この組では面積点数より間接経路数の変更が大きく影響し、確率下限0.25は改善しなかった。1 bounceの同画素は(8794,8542,8435)、2 bounceは(23920,22902,22470)。経路数の変更は標本列とMISも変えるため、原因を特定する証拠ではない。CPU画素中心近傍の16本は全て拡散材質36に一次ヒットしたが、GPUの個々の経路・サンプルとの一致は未確認。[画素別の記録](measurements/kitchen-vulkan-light-outlier-126.jsonl)。

分岐下限の比較は `-DRT_LEARNED_FLOOR=0.25`、指定なしは0.05。指定なしの再ビルドで元の4/4画像とSHA256が一致。下限変更は実験用で既定値を変更しない。独立seed、局所高サンプル参照、経路寄与AOVが残件。

## 参照画像の収束確認

同じVulkan policyシェーダーを64×64標本、GPU蓄積16フレームと64フレームで描画。GPU workloadはそれぞれ365.89 msと1556.74 ms。問題画素の赤は単発64×64の16391から16フレームで11258、64フレームで10859に変わった。64フレームを基準にしても16フレームとの差の全画面MSEは4.055で、独立した無誤差の正解とは扱えない。[比較値](measurements/kitchen-vulkan-reference-convergence-126.jsonl)。

4×4標本を16フレーム蓄積すると、64フレーム参照に対するMSEは既存policy 195.18、学習版1901.99。最大画素除外後は0.888と0.858。参照と候補の標本列は共有される場合があり、独立実行による分散推定ではない。高輝度画素の変動に間接経路数とバウンス数が影響するが、正確な寄与経路や原因は未特定。標本蓄積は既存機能の再測定で、学習版の根本改善ではない。
