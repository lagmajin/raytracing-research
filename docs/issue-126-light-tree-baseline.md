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
