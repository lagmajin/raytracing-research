# Vulkan プレビューの画質とメモリ

Windows、RTX 4070 Ti、Vulkan 1.4、Release、GLSL の対象は Vulkan 1.2。
[面光源の基本設定と比較](nri-vk-gbuffer.md)を参照。以下は Python での再現例。
ACES を使う場合だけ PyOpenColorIO が必要。通常の表示は Reinhard。

```powershell
python -m pip install opencolorio==2.6.0
python tools/hybrid_preview.py scenes/softbox_blocks.rt --backend vulkan --build-dir build --area-samples 24 --indirect-bounces 2 --indirect-samples 8 --mis --ssaa 2 --denoise --tone-map aces --output softbox.png
python tests/nri_vk_area_sampling.py --build-dir build
python tests/nri_vk_quality.py --build-dir build --aces
```

## 10項目と適用条件

1. GGX は既存の ggx、ggxms、ggxauto 材質を評価し、間接方向は可視法線から選ぶ。正面の試験で赤 1.62974656、解析値 1.62974662。完全な metallic/roughness 材質一式は対象外。
2. `--mis` は三角形・四角形の面積密度を立体角密度に直し、BSDF 経由の発光面到達と power heuristic で合成。標本数未指定時は面上8点。GGX パネルで面上32点と32経路の平均は面上64点の0.999991倍。単一シーンの一致であり不偏性の証明ではない。
3. `--env-importance` は緯度経度 HDRI の輝度と立体角で作った CDF を使用。環境側に一様成分を残す。64×48、32経路の輝点試験で RMSE は 0.34461 → 0.21287。参照平均 0.40022 に対して 0.40437。
4. `--adaptive-area` は一次面で灯ごとに独立した予備4点を評価し、変動が大きければ本番 N−4 点、その他は floor(N/4) 点。N は16〜64、既定32。予備点を画像に混ぜず、逆向きの MIS にも本番点数を使う。下表の理由で明示指定のみ。
5. `--ssaa 2` は縦横2倍、最大4倍。各層を線形で平均して元の解像度に戻す。2倍時は内部画素数と出力前の層容量が4倍。手動の高解像度平均と Light Mix 再合成を検査。
6. `--mipmaps` はアルベドの縮小段を生成して段間補間。一次面の勾配と二次面の近似を使用。64角の市松を縮小した試験で標準偏差 0.0872 → 0、平均 0.5。斜視の異方性は未対応。
7. `--instance-triangles N` は連続 N 三角形の平行移動を検出して BLAS を共有。材質とラスタ用頂点は元の並びを維持する。128三角形×8と光源で構築対象 1026 → 130、AS 格納量 81536 → 15744 バイト、画像一致。2三角形単位の小例では 4608 → 7680 バイトに増える。CPU の比較費用や構築用一時領域は別。
8. `--denoise` は深度・法線・材質を使った CPU の à trous フィルタ。1〜4段。4経路の間接光を独立な面積積分と比較して赤 RMSE 0.06408 → 0.01880。細部がぼける場合がある。`--denoised-pfm` で別保存。生の PFM と Light Mix は維持。
9. 共通の `--tone-map aces` は線形 Rec.709 を露出調整後に OCIO の ACES 2.0 SDR 100 nits で sRGB 表示へ変換。灰色 0.18、1、10 の8ビット値は約89、180、244。線形ファイルには適用しない。
10. Vulkan アダプターは頂点から位置を読み三角形の付帯情報を96から48バイトへ削減。通常の直接描画では G-buffer 専用のホスト読戻し領域を76から0バイト/内部画素、ガイド使用時は24に削減。最終画像の読戻しは別。実際の VRAM 常駐量は未測定。Light Mix は内部解像度で128 MiBとデバイス上限の小さい方を事前検査する。

## Issue の評価

#59 の予算配分を一次画素単位で試した。#67 の追記に合わせて全景、中央32×16、全景の絶対誤差99パーセンタイルを比較。64×32 の半影、赤成分、面上256×128点積分が参照。PNG は Reinhard 後の sRGB コード値。

|方式|予備込みの点数|線形平均 / 中央 / P99|PNG 平均 / 中央 / P99|
|---|---:|---|---|
|固定32|65536|0.00491 / 0.00548 / 0.01509|1.10 / 0.96 / 4|
|適応32|59396|0.00680 / 0.00751 / 0.03561|1.84 / 1.37 / 14|

点数は9.37%減るが誤差が悪化。点数は遮蔽レイ実行数や時間短縮率とは異なる。時系列タイル配分と逆分散合成は未検証。
#67 の光路診断に `--glass-events events.pfm` を追加。RGB は反射（全反射を含む）、透過、全反射を一度でも経験した経路の割合。重複しうる。全反射試験の中央は (1,0,1)。Snell 方向の追加抽選や体積集光の解決は未実施。
比較は個別の数値積分と既存の CPU・DXR・Vulkan の共通試験を使用。今回 Mitsuba との再比較は行っていない。
