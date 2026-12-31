# Ray Studio で未検証の実装候補

8a00a46 の実装と[既存のニューラル実験](transport-neural-tests.md)との比較。参照先の該当箇所を読んだ段階で、外部コードの実行・移植・実測はしていない。順位は初回の画質維持を優先した仮説。参照した版は [sources.json](sources.json) に固定した。

## 初回から試せる候補

1. [Arseny Kapoulkine の空間クラスタ分割](https://github.com/zeux/meshoptimizer/blob/f098fa617d9e063e47b1729a05bd15ba6e1db9e7/src/clusterizer.cpp#L1278)（MIT）。方向別の毛髪 BLAS 内で、空間的なまとまりと充填率を両立する分割を試す。元実装の対象は三角形。毛髪は端点と半径を含む箱で評価し、元 ID を保持する。等本数分割と同じ BLAS 数で重複、候補数、構築時間を比較する。空間分割だけでレイの省略は保証できない。
2. [Ali Behnoudfar の ZetaRay](https://github.com/alipbcs/ZetaRay/blob/6fd82f1e73360aa196e733e91b548bc95e19968a/Source/ZetaRenderPass/DirectLighting/Emissive/ReSTIR_DI_Temporal.hlsl#L119)（MIT）。発光三角形の候補を先に生成して共有する。既存の光源木を毎回たどる場合と比較する。点光源や面光源への転用時は抽選 PDF と MIS を合わせる。17 灯では準備費と画素間相関が不利になり得る。別案として [キュー間の待機位置](https://github.com/alipbcs/ZetaRay/blob/6fd82f1e73360aa196e733e91b548bc95e19968a/Source/ZetaCore/Core/RenderGraph.cpp#L497)を参考にする。外部アプリとの競合は別に測る。

## ニューラル候補

3. [AdamYuan の VkNRC](https://github.com/AdamYuan/VkNRC/blob/d204741a6d55822ce99182d0fba51d9b2ee785af/shader/src/nrc_indirect.comp)（MIT）。既存の画素別回帰と比較し、推論対象だけを集約して間接ディスパッチする。[移動平均の重み](https://github.com/AdamYuan/VkNRC/blob/d204741a6d55822ce99182d0fba51d9b2ee785af/shader/src/nrc_optimize.comp#L47)を推論用に分ける。最初は予測を経路配分のみに使い、鏡面・屈折・未知領域は通常追跡する。消灯直後の残像も測る。
4. [AroundCaliburn の NRCInVulkan](https://github.com/AroundCaliburn/NRCInVulkan/blob/73c96a421426994cd6e4ac91ff345d101cd06e5a/docs/nrc-design.md)（ルートは BSD 3-Clause）。推論用96 B、学習用80 Bの記録を分ける。フルHDで1画素1件の推論記録は約190 MiB。対象が1/8で物理確保も絞れれば約24 MiB。別途、学習領域、索引と不足時の通常追跡が必要。既存のWave集約単独とは区別する。
5. [tiny-cuda-nn の入力ごとの解像度制限](https://github.com/NVlabs/tiny-cuda-nn/blob/3daa6e5b8b8e0fa17971a1a20acfbb3754494b38/include/tiny-cuda-nn/encodings/grid.h#L69)（[ライセンス](https://github.com/NVlabs/tiny-cuda-nn/blob/3daa6e5b8b8e0fa17971a1a20acfbb3754494b38/LICENSE.txt)）。位置符号化を導入する場合、間接レイの広がりで参照階層を減らす。学習・推論の両方に同じ制限を使う。CUDA の命令性能を DXR/Vulkan に外挿しない。

## 採否

初回と学習後を分離し、同一視点・同一シード・同一照明で API 別に順序を入れ替える。幾何変更は交差 ID と線形画像一致、抽選変更は複数シードで独立高 spp 参照との誤差・高輝度側の誤差・同一時間の分散を確認する。初回の P95、構築・学習時間、ピーク VRAM を含める。予測値だけでは可視性を確定しない。
