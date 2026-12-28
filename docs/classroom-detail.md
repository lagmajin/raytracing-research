# ClassroomのGPU材質と窓の多重反射

[従来のノード変換](classroom-nodes.md) と同じ Windows、RTX 4070 Ti、Vulkan Release、Blender 4.3、OIDN 2.5.1 CUDA。rt_projected_vk と rt_nri_vk_gbuffer_probe をビルドし、リポジトリ直下から実行する。出力ごとに異なるシーン名を使い、.nodes は .rt と一緒に保管する。

```
python experiments/renderer-performance/check_blender_surface.py
python experiments/renderer-performance/blender_geometry.py main.blend detail.rt --cycles-room --gpu-nodes
python experiments/renderer-performance/blender_geometry.py main.blend glass.rt --cycles-room --gpu-nodes --pane
python experiments/renderer-performance/classroom_vk.py detail.rt detail.png --standard --frames 64 --resolve cuda --gpu-nodes
python experiments/renderer-performance/classroom_vk.py glass.rt glass.png --standard --frames 64 --resolve cuda --gpu-nodes
```

## 実装範囲

- Vulkanのroomnodes専用。Material OutputのSurfaceから接続を辿り材質ごとに4本のvec4をテクスチャ領域に格納。NoiseのScale、Detail、Roughness、ColorRampの両端、BumpのStrength、Distance、Invertを抽出。一次と間接の交点で評価する。一般のPrincipledへの接続も小さな別シーンで動作確認した。
- ワールド座標の3D値ノイズ。格子8点の補間と傾きを同時評価し、法線方向成分を除く。高さを前進差分で2方向にずらす場合の1オクターブ24格子参照を8に減らせる計算。導関数の積和は増える。Cyclesのノイズ関数とは異なる。整数Detailは最大4、周波数比2、ランプは2端点の線形補間。単一の代表ノイズを色と高さで共有するため、異なる枝、任意のMappingや多段のランプ、色ランプ経由の高さの微分を正確には再現しない。
- 教室では手続き材質に加え木材の伸長ノイズとテクスチャ輝度による粗さ変調、机の脚の元画像 base_bareMetal、反射率の再調整を含む。比較は一括変更で、ノード単独の画質効果は分離していない。
- 右窓の元の透明発光ポータルに、任意指定で一枚の無吸収平行板を追加。屈折率1.52。各偏光で界面反射率Rに対し板全体の反射率は R+(1-R)^2 R/(1-R^2)=2R/(1+R)。偏光別に和を取って平均。位相、厚さによる横ずれ、離れた複数枚の窓や個別のゴースト像は対象外。影レイは透過率を掛け、経路側は反射と直進を確率選択する。直進時は交点距離の次のfloatから再探索し、元のPDF・距離・バウンス数を保持する。共有辺や極端な斜入射の有限精度保証はない。

## 同一画角での比較

1920×1080、64 spp、間接4、Standard。Cycles 64 sppとの表示RGB RMSE。領域は従来と同じ。各実行5バッチの最後3回の中央値。描画はGPU timestamp、CUDAは同期処理、初期化・保存は除く。[測定列](measurements/classroom-detail.json)

|方式|描画 ms|CUDA ms|全体|天井|机|窓|
|---|---:|---:|---:|---:|---:|---:|
|旧版 node5repeat|877.67|14.68|31.836|16.696|28.316|53.306|
|材質 fiber5third|985.02|13.88|31.555|16.661|27.110|53.307|
|材質と板 pane5repeat|1028.89|13.89|31.666|16.646|26.743|53.892|

上表はCUDA処理が約14 msだった実行同士。負荷が変動し、材質のみは別の2実行で1682.73、2693.58 ms、板ありは1940.64 msも観測。各設定で画像誤差は再現したが速度差の厳密な分離はできない。旧版より遅く、既定は維持。元シーンにガラスがないため全体を合わせるなら材質のみを推奨する。

初期試行では直進透過をデルタ散乱としてMISをリセットし、光源ヒットを重複評価。机の明点が増えた。同一の初期材質で透過処理を修正すると全体32.620→31.902、机29.994→27.571。最終版ではさらに材質を調整した。

sub1 a264c74 の rendering/97、optimization/20、proof/23 は残余網チェックポイントの先行投資制限。固定の材質と単一の常駐シーンでは切替がない。新着 #91〜93 はKitchenとBathroomの非ボリューム輸送が対象で、今回の教室材質試験とは別に未検証。
