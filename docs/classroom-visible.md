# Classroom の可視法線と塗装

[前回](classroom-cycles.md)と同じ --openings 付き scene.rt と .nodes、RTX 4070 Ti、Windows Vulkan Release、1920×1080、4バウンス、Standard、CUDA OIDN。rt_projected_vk のビルド後に実行する。

```
python experiments/renderer-performance/check_visible_coat.py
python experiments/renderer-performance/classroom_vk.py scene.rt coat.png --standard --gpu-nodes --visible-coat --frames 64 --bounces 4 --resolve cuda
```

比較は --visible-coat を外し、出力名を変更。GPU 常駐 batch 2–4 中央値。構築、保存、フィルタを除く。[実測列](measurements/classroom-visible.json)の表示 RGB RMSE は前回と同じ Cycles 64 spp 参照と領域。coat13 は二次以降の Detail を1に制限してフレーム間の低偏差列をまだ導入していない中間試作。

|条件|spp|描画 ms|全体|机|窓|
|---|---:|---:|---:|---:|---:|
|ref13 旧|64|1275.37|27.487|26.398|25.301|
|coat13 試作|64|1326.39|27.072|25.121|24.675|
|gi13 新|64|1258.79|27.060|25.111|24.606|
|old16 旧|16|312.14|27.537|26.484|25.322|
|new16 新|16|311.60|27.098|25.171|24.631|
|new48 新|48|922.38|27.066|25.098|24.624|

- 異方性 GGX の伸縮座標系で球冠を抽選し、反射方向 PDF と直接照明 MIS を揃えた。塗装には視線角に応じて16–60%の VNDF と余弦抽選を混合。下半球への反射は打ち切る。CPU 倍精度の半球積分と抽選の有効率の差は3条件で0.00024以下。GPU 全域の保証はない。
- ニス面には入出射の透過と顔料層の内部反射を近似した。補正係数0.06は仮定で、分光吸収や実測木材の再現は未検証。異方性は既存の材質指定に従う。
- 初回散乱の2次元標本を画素別回転の R2 列でフレーム間に分散。間接ヒットの正規化ノイズは中心値に近似し勾配を省略。一次の木目と画像マップを維持するが、鏡越しの模様や非線形ランプの平均に偏りが出るため選択式。
- 各版の16対64 spp の表示差は3.544→3.440。標本が重複しデノイズも含むため独立分散や間接光単独の指標ではない。天井は64 spp で16.647→16.681と微悪化。等sppの時間差は小さく、48 spp の短縮には標本削減を含む。
- sub1 0d85c90 の複数枠復元と予測窓の研究は永続キャッシュを扱わない今回の経路では保留。更新順の先頭は #93 のまま。
