# Bedroom の効果を個別に比較する

[Bedroom](../bitterli-bedroom.md)の変換済み bedroom.rt を使う CPU / DXR の実験。Issue #38、#69〜#75 の初期実装。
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
人による嗜好評価、実写感、美しさ、清潔感は未検証。

## DXR とフルHD比較

```powershell
cmake --build build-hybrid-preview-dxr --config Release --target rt_dxr
$dxr = 'build-hybrid-preview-dxr/Release/rt_dxr.exe'
python tools/bitterli_benchmark.py --archive out/bedroom.zip --output out/bedroom-hd --size 1920
$dir = 'results/aesthetic/bedroom-dxr-1080p'
python experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --dxr $dxr --output $dir --all 1 --spp 32 --passes 12 --seed 42 --tone-map aces
python experiments/aesthetic/bedroom_details.py $dir
python experiments/aesthetic/check_bedroom_effects.py out/paired/bedroom/bedroom.rt $dxr
python tests/dxr_medium_slab.py $dxr
```

ZIP と小解像度の paired は [Bedroom 手順](../bitterli-bedroom.md)を参照。ACES 表示には opencolorio 2.6.0 を使用。
--cpu と --dxr は排他。指定した実行ファイルで最初の7系統を含む光輸送を計算する。
DXR は volume.dxil.checker を追加し、媒質とテクスチャ・滑らかな法線を同時に使用する。
設定用マスクとシーン変換は Python。各回同じシーンに開始seedから順に1ずつ増やした乱数を使い、
線形RGBを倍精度で平均する。1回ごとにプロセスを起動するため、シーンの再読込・構築コストがある。
撮影の2系統は両バックエンド共通のNumPy処理。毎回の描画に撮影ノイズを加えて平均すると強度が変わるため、平均後に1回だけ適用する。
details.png は左がOFF、右がONで、各段の同じ座標を等倍で表示する。

Windows Release、RTX 4070 Ti、1920×1080、深度8、各32 spp×12回、seed 42〜53、全項目強度1と全OFFで測定。
GPU dispatch 合計はOFF 6.05秒、ON 6.69秒。再起動・読込・平均化込みの時間は38.35秒と35.42秒。
単一試行であり、後者の短縮は性能改善を意味しない。全ONの壁や暗部には散乱とセンサーの粒状感が残る。
切り分けには transport.pfm と final.pfm を同じ表示変換で比較する。
160×90、2 sppで各効果単独の画素変化を確認。4 spp、seed 0の全OFFは従来のDXR出力とPFMバイト一致。
均質箱および全1格子内で、定数色テクスチャと吸収の積が解析値に一致することも確認した。
