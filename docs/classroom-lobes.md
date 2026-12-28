# Classroom を第一反射と光路長で比較する

[前回の point-fixtures 入力](classroom-fixture.md) と元の main.blend。Windows、RTX 4070 Ti、Release Vulkan と Blender 4.3 OptiX、1920×1080、48 spp、最大4バウンス指定、デノイズなし。カメラは同じ設定を変換しているが標本列、深度の数え方、透明面処理、近似材質と配光は異なる。Vulkan は rt_projected_vk と rt_nri_vk_gbuffer_probe を再ビルドする。比較スクリプトには OpenEXR 3.5.5、NumPy、Pillow を使用。

```
python experiments/renderer-performance/blender_reference.py main.blend cycles18.exr --samples 48 --passes
python experiments/renderer-performance/classroom_vk.py point17.rt vk18.png --standard --gpu-nodes --fixture-mode lobes --frames 48 --bounces 4 --resolve box
python experiments/renderer-performance/compare_classroom_passes.py cycles18.exr vk18.pfm compare18
```

## 分類と検算

Cycles の Diff、Gloss、Trans それぞれで Col を Dir、Ind に掛けて RGB 寄与を復元し、Emit と Env を加算。Vulkan は最初の散乱で分類し、塗装の反射は色ごとの寄与比で分離した。光源に1散乱で到達した経路を直接光、2散乱以上を間接光とする。前回の窓パスと分類が異なる。Direct と Indirect は同じ6面を別方向に合計するため、材質別の合計に足さない。補助の Base Color は Cycles の DiffCol と Vulkan の顔料色で、ローブの重みを含むかどうかが違う。

線形 RGB の再合成 RMSE は Cycles 4.52e−8、Vulkan 5.22e−8。これは加算の検査で分類の同一性は保証しない。Vulkan は合成、7成分、補助色の9面で GPU とステージングに各298,598,400 B。初回診断描画470.91 ms、Cycles はファイル出力込み5.73秒。区間が異なるため速度比は算出しない。

## [領域別集計](measurements/classroom-lobes.json)

値は平均線形輝度、各組は Cycles / Vulkan。矩形は物体マスクではなく、特に床は椅子の間の小領域に限定。

|領域|拡散光|鏡面光|合成|
|---|---:|---:|---:|
|手前天板|.3316 / .1879|.0464 / .0849|.3780 / .2728|
|床|.1332 / .0585|.0049 / .0390|.1381 / .0975|
|教卓前面|.0599 / .0160|.0000 / .0108|.0599 / .0268|

窓周辺は直接光 .4607 / .3352 と間接光 .2234 / .3265 の相殺がある。全画面の鏡面直接光では上位2,074画素が二乗差の95.6%を占める。最大差は金属フレーム (1020,861)。ハイライトの位置ずれ、少数標本の分散、粗さと光源モデルを分離するには複数シードと高標本参照が必要。

## [顔料だけを変えた検証](measurements/classroom-pigment.json)

同じ場所に point17.rt と同じ .nodes のコピーを別名で置き、入力内の varnish の RGB だけを noden7（天板）1.6倍、mapn4（床）1.55倍、map10（教卓）2.7倍に変更。名前は今回の変換結果に依存する。照明と粗さは固定。線形 RGB RMSE は天板 .1409→.0926、床 .0705→.0511、教卓 .0572→.0345。全画面は .2120→.2108 にとどまり、天板の鏡面光は .0849→.0852。顔料の不足は局所差の一因で、鏡面過多は残る。反射光経由の影響もあり、個々の材質の単独寄与ではない。係数は同じ画像で選んだ試験値で既定には入れていない。

サブ研究は記録済み2418c85、Issue更新順先頭は #93 のまま。
