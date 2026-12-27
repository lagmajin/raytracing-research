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

## 質感の再調整版

`--refined` は既存の9系統を保ったまま、床、壁、窓光、空気、光学、センサーの応答を切り替える。
Python の opencv-python が必要。デノイズは独立したオプションで、全効果0のときは元画像をそのまま返す。

```powershell
./tools/get_oidn.ps1
python experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --output results/aesthetic/refined-full --refined --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe --all .5 --seed 42 --spp 32 --passes 12 --tone-map aces
python experiments/aesthetic/test_bedroom_refined.py
```

- 床はMesh060のUV範囲に合わせて木目を2×4回展開する。長短2スケールの方向性のある反射率変化と、壁際から18 cmの距離で1/eに減衰する埃を重ねた。UVと床の寸法はこの配布版専用。家具周囲の掃除履歴は含まない。テクスチャ拡大でメモリと変換費用が増える。
- 窓はRGBごとの増減を対にして合計を保つ。空気の散乱係数の上限は0.002/m、壁の青反射率の減少は最大5.5%。
- 線形平均後のHDR画像にOIDN 2.5.1をCPUで適用し、狭い散乱と広い散乱を元画像と混合する。周辺減光は半径の二乗から計算し、撮影ノイズは分散の94%を色間で共有。測定した実機の特性ではない。
- 1920×1080、DXR、384 spp、seed 42〜53、50%で比較。8ビットACES表示の左上の壁（x=70〜249、y=90〜199）で水平方向の隣接RGB差のRMSを測定。従来5.40、従来に同じOIDNを加えると0.88、再調整版＋OIDNは0.50。撮影前・デノイズ前は5.28→5.07。局所的な滑らかさの指標で、収束誤差や嗜好評価ではない。細かい木目を平滑化する可能性がある。
- 計測時は前回のOFFを再利用。再調整版の準備0.46秒、DXR実行12回と平均40.15秒、OIDN起動・入出力込み0.95秒、撮影処理0.78秒。上記コマンドではOFFも描き直す。

## 家具の角、木と布の反射、窓の表示（#69、#70、#73、#75）

個別に切り替える追加実験。元の OBJ と通常のベンチマークは変更しない。面取りの準備だけ Python 3.11、bpy 4.3.0、NumPy 1.x の別環境を使用。出力先は新しいディレクトリを指定する。

```powershell
out/bevel-env/Scripts/python.exe experiments/aesthetic/bedroom_bevel.py out/bedroom-hd/bedroom/bedroom.rt out/bedroom-rounded-v5
python -u experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --output results/aesthetic/bedroom-dxr-hd-studio --all .5 --refined --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe --spp 32 --passes 12 --seed 42 --tone-map aces --bevel-dir out/bedroom-rounded-v5 --finishes --highlight-rolloff
python experiments/aesthetic/test_finishes.py build/rt_render.exe build-hybrid-preview-dxr/Release/rt_dxr.exe
```

- `--bevel-dir` は木製家具の既存の斜面に 0.6 mm 幅、3 分割の丸みを加える。加工後の頂点から元の表面までの最近距離が幅を超える場合は周囲の辺を除いて再試行する。7 メッシュ中 5 個の 596 辺を採用。Mesh006 は長い突起、Mesh007 は対象辺なしで元形状を使用。頂点の検査では面の自己交差を完全には排除できない。
- `--finishes` は通常の CPU と DXR パストレース用。シーン構文は `material name varnish R G B alpha`（中性 F0=0.04 の GGX と拡散、床 0.29、家具 0.21）、`material name fabric R G B strength`（拡散と斜め方向の光沢、0.30〜0.55）。末尾の値は共に 0.125〜1。簡易モデルで、実測 BRDF や厳密なエネルギー保存の検証は未実施。Vulkan と特殊な分割パスは対象外。
- `--highlight-rolloff` は表示直前に RGB 最大値の 2.5 超過分 x を 3x/(3+x) に圧縮し、RGB 比を維持する。線形 PFM は保存時に圧縮しない。均一発光の窓に屋外の情報はない。
- [camera-research の円盤フィルタ](https://github.com/lagmajin/camera-research/blob/bf13eae9e3fbd4946d68b7cc3346d36acc5c2a5d/experiments/pwm_rolling_shutter/pwm.cpp) を `--refined --defocus-px 1` で試せる。線形 RGB に画素中心の円盤カーネルと端複製を適用する。半径 0〜16 px。深度一定の近似で、半径 1 でも細い柄が甘くなったため既定は 0。一定色、中央の点、半径ゼロを検査した。

RTX 4070 Ti、Release DXR、1920×1080、32 spp × 12、深度 8、seed 42〜53、9 項目 50%、OIDN、ACES。前回の refined と比較。追加版は半径 1 で試した後、同じ再構成済み HDR から半径 0 で仕上げた。右窓内 x=1700〜1799、y=300〜699 の平均 RGB は (248,248,248) から (233,233,234)、全画面の RGB 中央値は 146 から 147。元画像も最大 254 で 255 へのクリップはなかった。各変更の単独寄与は未分離。追加版の描画と平均は 39.81 秒、OIDN は 0.90 秒。CPU と DXR の Bedroom 160×90、32 spp、seed 42 の線形 RGB 平均はそれぞれ (2.277,2.130,2.083)、(2.287,2.140,2.093)。画像一致や Mitsuba 3 との精度比較は未検証。

## 薄レンズと絞り形状、倍率色収差と歪曲（#73）

[カメラ研究の参照箇所](https://github.com/lagmajin/camera-research/blob/bf13eae9e3fbd4946d68b7cc3346d36acc5c2a5d/experiments/pwm_rolling_shutter/pwm.cpp) は polygon_pupil と apply_chromatic_aberration、半径方向の逆写像。正多角形の瞳を等面積の三角形に分割して既存の CPU 薄レンズを拡張し、通常の DXR パストレースでも開口から合焦面に向けて一次レイを生成する。半径ゼロで従来のピンホール。シーンに focus 3.2、aperture 0.028、aperture-blades 6 を各一行で記述できる。focus は光軸方向の距離、aperture は外接半径。枚数 0 は円、3〜32 は正多角形。平均露出を維持し、面積に比例した減光は行わない。六角形と円では同じ外接半径で開口面積が異なる。

上の家具版コマンドに次のオプションを追加し、出力先は条件ごとに変更する。均一な円盤ぼけは無効にする。

| 条件 | 追加オプション |
|---|---|
| 基準 | なし |
| 円形 | --focus 3.2 --aperture .028 |
| 六角形 | --focus 3.2 --aperture .028 --blades 6 |
| 六角形と収差 | --focus 3.2 --aperture .028 --blades 6 --ca .0008 --k1 -.005 |

DXR Release、RTX 4070 Ti、Bedroom 1920×1080、32 spp × 12、seed 42〜53、深度 8、9 項目 50%、OIDN 2.5.1 CPU、ACES。基準と家具データは前回の結果を再利用。六角形の再構成後の同じ線形 HDR に収差を適用。画像隅を半径 1 とし、歪曲と RGB 倍率の逆写像を合成して色ごとに 1 回補間した。収納の鏡の輪郭に奥行きによるぼけ、窓枠に色ずれが見える。効果を観察しやすいよう開口を大きく設定した。実レンズの校正値、回折、軸上色収差、複数レンズ面の追跡は含まない。

検証は ctest の dof と rt_tests、test_bedroom_refined.py、python experiments/aesthetic/test_pupil.py build/rt_render.exe build-hybrid-preview-dxr/Release/rt_dxr.exe。96×96、512 spp の発光面で形状と重心、総和の差 8% 未満を検査した。図示用は DXR 16384 spp。CLI は 160×90 でも確認。特殊な分割パス、Vulkan、Mitsuba 3 との比較は未検証。
