# Bedroom の効果を個別に比較する

[Bedroom](../bitterli-bedroom.md)の変換済み bedroom.rt を使う CPU 専用の実験。Issue #38、#69〜#75 の初期実装。
指定がなければ全効果オフ。各スイッチは単独で強度1、数値を付けると0〜1。--all の後に個別指定を優先する。
元のシーンを上書きしない。出力先は新規ディレクトリ。素材への相対パスに空白や # を含めない。

```powershell
$scene = 'out/paired/bedroom/bedroom.rt'
python experiments/aesthetic/bedroom_effects.py $scene --cpu build/rt_render.exe --output results/aesthetic/one --roughness .6
python experiments/aesthetic/bedroom_effects.py $scene --cpu build/rt_render.exe --output results/aesthetic/mixed --all .4 --no-dust --no-sensor
python experiments/aesthetic/check_bedroom_effects.py $scene build/rt_render.exe
```

|スイッチ|強度1の仮定|
|---|---|
|--surface|床のアルベドをテクセル単位で±9%変化|
|--roughness|アルミ部品ごとのGGX αを0.2±0.07で均等に配分し順序を乱数化|
|--tolerance|壁の絵の配置を上下2 mm移動。1単位を1 mと仮定|
|--dust|床のUV上で約8%のテクセルに埃色を40%混ぜる。マスクはdust.png|
|--aging|WallsBSDF の青反射率を15%低下|
|--air|均質箱の散乱係数0.02/m、吸収なし、g=0.35|
|--lights|同じ面積の窓光源の放射輝度を±12%変え合計を維持|
|--optics|周辺減光を半径の二乗に比例させ四隅で約32%減光|
|--sensor|線形RGBの信号依存ノイズを正規近似。分散は信号/4096＋0.001²、負値を切る|

seed ごとに効果別の乱数系列を使用。元の original.pfm、シーン変更時の transport.pfm、撮影後の final.pfm を保存。
PNG は同じ Reinhard 表示。settings.json に強度、係数、実行順、seed、各工程の秒数を残す。
カメラだけの変更では再描画を省く。全オフは元のPFMをそのままコピーする。

160×90、2 spp、深度8、seed 42で9系統の単独変更を確認。配置変更の差は23画素、粗さは109画素。
全0.7の試行では元描画4.18秒、準備0.056秒、再描画4.17秒、撮影処理0.0023秒。全オフは別実行の元画像ともバイト一致。
低sppでは配置変更や散乱による経路差をノイズと区別できない。床模様はUV反復に依存し、配置ずれは浮きや貫通を生み得る。
窓はLED実測モデルではなく、埃も使用履歴からの予測ではない。実面取り、熱揺らぎ、個別LED、色収差とデモザイクは未実装。
本解像度・別seedでの嗜好評価、実写感、美しさ、清潔感は未検証。
