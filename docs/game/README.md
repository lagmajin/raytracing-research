# ゲーム描画技術からのレイトレーシング研究

個々のプローブは用途と再現条件を分けて記録する。合成モデルの件数、実レンダラーのCPU時間、GPU時間は互いに置き換えられない。既定のレンダリング経路への採用は各資料に明記する。

Issue #52 の照明器具に関する解析は別カテゴリの[長方形灯の近接場](../lighting/rectangle-nearfield.md)に記録する。

| Issue | 主題 | 実験と記録 |
|---|---|---|
| #51 | 適応シェーディング・経路予測 | [合成適応](adaptive-shading-probe.md)、[厳密fallback](ray-prediction-probe.md) |
| #53 | 動的形状の更新優先 | [合成モデル](hit-update-probe.md)、[CPU BVHの反例](hit-update-renderer-probe.md) |
| #54 | 静的・動的な遮蔽分離 | [合成モデル](shadow-split-probe.md)、[CPU BVH](shadow-split-renderer-probe.md)、[直接照明画像](shadow-split-direct-image.md) |
| #55 | Portal/PVS | [保守的な2D棄却](portal-pvs-probe.md)、[2部屋のCPU BVH](portal-pvs-scene-probe.md) |
| #56 | 画面空間反射 | [遮蔽と画面外の反例](screen-reflection-probe.md)、[CPU BVHの反射レイ](screen-reflection-renderer.md) |
| #57 | Surfel GI | [薄い面と照明変動](surfel-probe.md)、[3D直接照度代理](surfel-3d-probe.md) |
| #58 | 確率的フィルタリング | [法線のCPU/DXR比較・wrap](stochastic-normal-render.md)、[共有と独立の結合確率](../../experiments/game/shared_texture_joint_probability.md)、[CPUテクスチャwrap](cpu-texture-wrap-optimization.md)、[色とCPU](stochastic-texture-filtering.md)、[CUDA明示ロード](stochastic-texture-gpu.md)、[ハードウェア補間](stochastic-texture-sampler.md)、[重みゼロのmip省略](mip-zero-weight.md) |
| #59 | タイル予算 | [合成分布](tile-budget-probe.md)、[CPU描画](tile-budget-render.md)、[pilot分割と材質変更](tile-budget-split-temporal.md) |
| #60 | FrameGraph | [寿命と非同期の反例](framegraph-probe.md) |
| #61 | 法線コーン | [一方向面の合成検証](normal-cone-probe.md) |
| #62 | Work Graphs | [GPU機能照会](work-graphs-caps.md)、[最小グラフ](work-graphs-minimal.md)、[分類](work-graphs-classification.md)、[間接dispatch比較](work-graphs-compaction.md) |
| #63 | 仮想テクスチャ | [常駐モデル](virtual-texture-probe.md)、[Sampler Feedback機能照会](sampler-feedback-probe.md)、[GPU記録・resolve](sampler-feedback-runtime.md)、[DXR試行の停止](sampler-feedback-dxr-attempt.md) |

## 参照元の更新確認

2026-12-26に `tools/check_sources.ps1` で更新を確認し、GitHubのcompareで変更ファイルとコミット要約を確認した。`provable-skips` は `7385141`→`8f8316d` で、残差リサンプリングの条件付き分散と研究索引の追加。`computational-finance-cg` は `3b93c73`→`db7be01` で、税・疫学・待ち行列などの独立した数理例の追加だった。現ループでは更新の概要だけを確認し、レンダラーへの直接移植や性能効果は評価していない。残差リサンプリングとレイ/光源再標本化の関係は別途、推定対象と重みをそろえて検証が必要。確認した先頭コミットは `docs/sources.json` に記録する。
