# #126 Kitchenの既存光源選択の基準測定

RTX 4070 Ti、driver 621.47、DXR Release、Kitchen small.rt 320×180、32 spp、depth 6。GPU常駐17回の先頭2回を除外し、3 seedごとに一様選択と既存Light TreeをABBAまたはBAABの順でそれぞれ2起動。起動ごとのGPU dispatch中央値の中央値は一様10.3793 ms、Light Tree 10.9471 ms。AS構築の中央値はそれぞれ16.3415 msと15.3769 msで、初期化や転送はdispatch時間に含まない。各seed・方式内の2出力のSHA256は一致した。方式間は乱数から異なる標本を選ぶため一致を要求していない。

生データは [JSONL](measurements/kitchen-light-126.jsonl)、実行スクリプトは experiments/renderer-performance/kitchen_light_compare.py。これは既存機能の基準測定で、Issueで提案された学習型カットは未実装。画像誤差、高サンプル参照、Vulkan、光源数を増やした場面は未測定。Light Treeを一律に遅いと結論しない。
