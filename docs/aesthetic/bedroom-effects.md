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

## 口径食、球面収差、光芒、ゴーストと室内の調整

[GraphicsLab の瞳モデル](https://github.com/lagmajin/GraphicsLab/blob/a0864abcf6f21ec7225782149f6eb34ae5820370/shaders/lib/lens_optics.hlsli)、[LightRaysLensFlareSim の瞳光線](https://github.com/lagmajin/LightRaysLensFlareSim/blob/8b2d0de28b93ca900d2cab032564953dc4460483/pupil_rays.py)、[camera-research の波面と回折](https://github.com/lagmajin/camera-research/blob/bf13eae9e3fbd4946d68b7cc3346d36acc5c2a5d/experiments/pwm_rolling_shutter/pwm.cpp) を参照。個別の測定値や実レンズ処方に合わせた校正は行っていない。

```powershell
python experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --output results/aesthetic/bedroom-lens-interior --all .5 --refined --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe --spp 32 --passes 12 --seed 42 --tone-map aces --bevel-dir out/bedroom-rounded-v5 --finishes --highlight-rolloff --focus 3.2 --aperture .028 --blades 6 --ca .0008 --k1 -.005 --pupil-shift .51 --spherical .14 --spikes .18 --ghost .35 --interior
python experiments/aesthetic/test_lens_effects.py build/rt_render.exe build-hybrid-preview-dxr/Release/rt_dxr.exe
python experiments/aesthetic/pupil_interval.py build-hybrid-preview-dxr/Release/rt_dxr.exe
```

- CPU と通常のインライン DXR で lens-effects の第1引数が射影した遮光円の移動量、第2引数が球面収差。遮断した標本はゼロとして平均する。球面収差は Z40 の半径方向の微分に比例する変位を合焦面に加える。DXR の係数はそれぞれ 1/511、1/255 刻み。画面外寄りの小光源テスト（240×96、256 spp、shift .95）で遮光後の光量比は CPU .555、DXR .558。
- 共通の線形 HDR 処理で正多角形の瞳の FFT 強度を正規化し、193×193 の回折像を混合する。ゴーストは二つの近軸二回反射経路を仮定し、各面の反射率 4% と倍率の面積補正を用いる。画面外光源、波長別の回折、瞳の位置ごとの PSF 変化は対象外。面光源が主の Bedroom では光芒が目立たないため、別の高輝度点でも検査した。
- --interior は窓の放射輝度を方向別に変え、基準光源に 1.52 倍を掛ける。実際の屋外形状はない。木目の赤成分で粗さと反射率を変え、寝具と壁には手続き的な微小法線と濃淡を加えた。絨毯は既存の毛足に方向を持つ法線と斜めからの光沢を追加。黒い絵は既存の約 10.6 mm の厚みを使い、弱い塗膜反射を追加。照明は金属の反射率と粗さ、ガラスの透過色と屈折率を調整した。寝具の実際の厚みや繊維間の多重散乱、微細なしわによる自己遮蔽は未実装。家具は 0.7、0.9 mm で加工可能な辺が減ったため 0.6 mm の 596 辺を使用した。
- フル HD 比較は前節と同条件。前回の六角形＋収差を再利用し、上の追加光学のみ、追加光学と室内、室内のみのピンホールを描画した。絨毯の 60×30 領域（左上 280,1010）の平均表示 RGB は前回 (7.5,6.0,5.3)、追加光学と室内 (31.7,31.3,33.4)。照明と材質が同時に変わるため単独の寄与は未分離。過去の variant.rt を使い、追加光学の後処理は OIDN 出力に別途適用。上の一括 CLI は CPU と DXR で 160×90、2 spp で確認した。

### DXR の瞳の区間抽選

通常の rt_dxr に --pupil-interval を加えると[二つの開口の共通部分の面積重み](https://github.com/lagmajin/rendering-notes/blob/main/optics/pupil-clipping.md)を使う。既定では遮断標本を捨てる。RTX 4070 Ti、Release、DXR 1.2、32 spp の実測。

| 比較 | 既定 | 区間抽選 |
|---|---:|---:|
| 一様発光面、512×256、seed 42、画素中心での円の重なりに対する RMSE | 0.08099 | 0.06199 |
| 同じ入力、resident 9 回の中央値 ms | 1.146 | 1.169 |
| Bedroom 室内＋追加光学、1920×1080、線形 RGB の RMSE の平均 | 0.31798 | 0.25826 |
| 同じ入力、GPU dispatch 中央値 ms | 506.78 | 523.29 |

Bedroom は上の variant.rt に対し rt_dxr variant.rt frame.pfm 32 61 8 の末尾にオプションを有無で切り替え、seed 61〜63 で各 1 回ずつ交互に実行。参照は seed 42〜53、384 spp の既定方式。いずれも OIDN と撮影処理の前。参照にもノイズが残る。遮断による早期終了が減るので単純な高速化にはならず、少数試行のため既定化を保留した。

## 掛け布団の厚み、繊維の多重散乱、窓外の遠景

```powershell
python experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --refined --interior --bevel-dir out/bedroom-rounded-v5 --all .5 --aperture .028 --focus 3.2 --blades 6 --ca .0008 --k1 -.005 --pupil-shift .51 --spherical .14 --spikes .18 --ghost .35 --highlight-rolloff --tone-map aces --spp 32 --passes 12 --seed 42 --bedding --fibers --outside --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --output results/aesthetic/bedroom-dxr-valley
python experiments/aesthetic/test_bedroom_loft.py build/rt_render.exe build-hybrid-preview-dxr/Release/rt_dxr.exe
```

三つのオプションは独立。元の OBJ は変更しない。比較は前節の室内＋レンズを基準にした。鋭さの比較には --aperture、--focus、--blades、--ca、--k1、--pupil-shift、--spherical、--spikes、--ghost を外したピンホールでも、前回版、寝具のみ変更、寝具と遠景を変更した版を描画した。

- --bedding は Mesh041 の上下の面を、法線方向と位置から区別する。最初の上下を一緒に上げる変形では足元が浮いた。裏面をマットレス側へ寄せ、裾と折り返しへの変位を弱めた。UV の継ぎ目では同じ位置に同じ変位を与え、面積重みで法線を作り直す。変形前後の各面の外積の内積が正であることを検査する。全自己交差や他の物体との接触を解いた布シミュレーションではない。|x| < 0.14 m、|z−0.32| < 0.04 m で法線 y 成分が ±0.7 を超える上下の頂点群の高さ中央値の差は 1.95 → 65.21 mm。枕の Mesh034、068 の最高点は約 36 mm 上昇した。BlanketsBSDF は棚の畳んだ布なので除外。
- --fibers は BedsheetsBSDF を fabric と surface-detail fiber に設定する。[GraphicsLab の散乱利得](https://github.com/lagmajin/GraphicsLab/blob/a0864abcf6f21ec7225782149f6eb34ae5820370/shaders/lib/ggx_energy.hlsli) を参考に、繊維層から抜ける割合 E(μ)=1−0.72α(1−μ) と余弦平均 A=1−0.72α/3 を仮定した。RGB 各成分の反射率 ρ に対し、π 倍 BRDF を ρ E(i)E(o)/A + [ρ² A/(1−ρ(1−A))] (1−E(i))(1−E(o))/(1−A) とした。後半は繰り返し散乱の等比級数。ρ=1 なら半球余弦積分は 1。個々の糸の光路、透過、実測した布の位相関数は含まない。白色炉テスト（48×32、256 spp、seed 42、微細な反射率変化 0.97〜1 を含む）の平均は CPU 0.984891、DXR 0.984898。
- --outside は [GraphicsLab の大気モデル](https://github.com/lagmajin/GraphicsLab/blob/a0864abcf6f21ec7225782149f6eb34ae5820370/shaders/lib/atmosphere.hlsli) の光学的厚みを簡略化し、空、雲、山並み、樹林を 2048×1024 の線形 PFM に生成する。材質の albedo-map を指定してから surface-detail panorama を使い、放射方向に応じた倍率をカメラ、反射、間接光、直接光サンプルに共用する。窓の外の幾何は無く、視点移動による近景の視差は生じない。光源強度に対する 0〜1 の倍率なので室内の明るさも変わる。二つの窓で画像を共有し、同一シーン読み込み中の同じパスの材質画像の読み込みとミップ生成を 2 回から 1 回に減らした。
- RTX 4070 Ti、Release、インライン DXR、1920×1080、32 spp × 12、seed 42〜53、深度 8、OIDN 2.5.1 CPU、ACES。上の一括実行で追加版の準備 1.78 秒、描画 12 回と平均 46.43 秒、再構成 0.85 秒、撮影処理 1.45 秒。比較用のピンホール版は前節のシーンと OIDN 設定を再使用。小サイズの一括実行は CPU と DXR で 160×90、2 spp。Mitsuba 3 と Vulkan は未検証。

## 木の塗膜、布の方向性、板ガラス、接触陰影

```powershell
python experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --refined --interior --bevel-dir out/bedroom-rounded-v5 --all .5 --aperture .028 --focus 3.2 --blades 6 --ca .0008 --k1 -.005 --pupil-shift .51 --spherical .14 --spikes .18 --ghost .35 --highlight-rolloff --tone-map aces --spp 32 --passes 12 --seed 42 --bedding --fibers --outside --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --output results/aesthetic/bedroom-dxr-layers --clearcoat --weave --glazing --contact
python experiments/aesthetic/test_bedroom_layers.py build/rt_render.exe build-hybrid-preview-dxr/Release/rt_dxr.exe
```

- --clearcoat は木製家具と床の varnish に surface-detail coat を設定する。[GraphicsLab の塗膜と下地の分離](https://github.com/lagmajin/GraphicsLab/blob/a0864abcf6f21ec7225782149f6eb34ae5820370/shaders/lib/coat_sampling.hlsli)を参考に、木目で変化する GGX の α を 0.72 倍（下限 0.125）にし、木地反射に入射・出射の Schlick 透過率と内部反射の係数 1/(1−ρ Favg) を掛けた。Favg は 0.04+0.96/21。角度ごとの粗面透過を積分した表を使わない近似で、厳密なエネルギー保存は未検証。
- --weave は --fibers を含む。surface-detail weave で寝具の接平面上の二軸に別の強さの方位角変調を加える。単一散乱項に対して相反で、固定した出射方向に対し入射方位角で平均した倍率は 1。多重散乱項を維持する。軸はワールド座標から投影するため布の UV や縫い目には追従しない。
- --glazing は --outside を含む。surface-detail glazing で無吸収の平行板（厚さ 6 mm、屈折率 1.5）を窓の発光面に重ねた。片面の反射率 F に対し、透過は (1−F)/(1+F)、反射は 2F/(1+F)。反射一本を表面と裏面に確率分配し、裏面では屈折角に応じて出発点をずらす。高次の反射位置は最初の裏面反射にまとめた。窓の端でガラスから出る経路や複層ガラスは含まない。
- --contact は contact-shadow を指定した床、木製家具、布、壁などの一次ヒットで余弦分布の短いレイを一本追加。4 cm 以内の最近距離 d に応じ、寄与に 1−0.42(1−d/0.04)² を掛ける。既に光輸送で生じる遮蔽と重なる演出で、物理基準の比較では外す。

前節と同じ Bedroom、RTX 4070 Ti、Release、インライン DXR、1920×1080、32 spp × 12、seed 42〜53、深度 8、OIDN、ACES。前回保存した基準と今回の四項目併用を同じ露出で比較した。ガラスによる減光を含む。GPU dispatch 合計は前回 7.08 秒、今回 8.46 秒。ビルドやテストが並行する別実行で、個別の負荷や速度差を確定する測定ではない。前節と同じピンホール比較も描画。CPU と DXR の一括 CLI は 160×90、2 spp でも確認した。

検証用の小シーンで、木の正面付近の平均値は既存の wood に対して CPU 1.304 倍、DXR 1.304 倍。照明とカメラを 90 度回した布の平均値比は 1.705、1.704。壁際 2 列の平均値の接触陰影あり／なしは 0.871、0.868。斜めから映した細い発光帯の反射は両方とも x=96〜98 と 110〜113 の二峰。ガラスの白色炉も確認。室内の明るい窓では二重像は目立ちにくい。特殊な分割パス、Vulkan、Mitsuba 3 との比較は未検証。

## UV weave, geometric contact and resident DXR passes (#75)

GraphicsLab [normal_mips.h](https://github.com/lagmajin/GraphicsLab/blob/a0864abcf6f21ec7225782149f6eb34ae5820370/src/normal_mips.h) inspired separating resolved slopes from their variance. We reviewed quality_sampling.hlsli but kept seed order for repeatable comparisons. On CPU and DXR, --weave now selects woven-uv. The projected dP/dU follows cloth UVs. Crossing periodic threads (192 cycles per UV, slope amplitude 0.16) fade with the ray footprint. The missing slope variance (0.16² − filtered amplitude²)/2 broadens the lobe. Singular UVs fall back to fiber shading. UV alignment and density are assumptions, especially for generated triangle coordinates. No measured yarn data or inferred image orientation.

--contact selects contact-geometry. Use the oriented face normal for offsets and hemisphere checks in direct, environment and continuation sampling, retaining the shading normal for appearance. This drops the extra 4 cm occlusion query and its artificial darkening. Flat faces retain natural transport shadows. Strong normal deviations may clip directions. --legacy-shading restores the earlier comparison modes.

    python experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --refined --interior --bevel-dir out/bedroom-rounded-v5 --all .5 --aperture .028 --focus 3.2 --blades 6 --ca .0008 --k1 -.005 --pupil-shift .51 --spherical .14 --spikes .18 --ghost .35 --highlight-rolloff --tone-map aces --spp 32 --passes 12 --seed 42 --bedding --fibers --outside --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --output results/aesthetic/bedroom-dxr-weave-final --clearcoat --weave --glazing --contact
    python experiments/aesthetic/test_bedroom_weave.py build-hybrid-preview-dxr/Release/rt_dxr.exe
    python experiments/aesthetic/benchmark_bedroom_passes.py build-hybrid-preview-dxr/Release/rt_dxr.exe results/aesthetic/bedroom-dxr-weave-final/variant.rt

Compare against 9304fb2 at 1920×1080, depth 8, 32 spp × 12 (seeds 42–53), also with lens effects removed. Full-frame changes are subtle. In the controlled UV rotation probe the response ratio was 1.6984 CPU / 1.6989 DXR. Degenerate UVs matched fiber. In the flat contact probe the mean near the wall rose from 0.3334 to 0.3832 CPU and 0.3234 to 0.3735 DXR, still below open values 0.5546 / 0.5503. No Mitsuba reference or Vulkan validation in this experiment.

Release DXR 1.2, RTX 4070 Ti, same updated scene for both timings. Separate processes first, then --batch-passes 12 reusing pipeline, textures and acceleration structures. Wall 48.306 → 11.918 s including startup and readback, excluding denoise, lens post and PNG. GPU dispatch sum 8457 → 8530 ms. Single pair with possible background shader compilation. Savings come from setup and I/O. Twelve dispatches and readbacks remain. Sequential double accumulation then float output matched exactly (maximum absolute linear RGB difference 0). Static inline beauty only, counters cover the last pass. --separate-passes keeps the old process layout.

## Sheared yarns and grazing contact (#75)

Repeat the preceding command with output bedroom-dxr-yarn. Compare with 79f0352. Bedroom has printed albedo, no measured thread directions. Following the controlled panel approach in GraphicsLab tools/study_normal_derivatives.py, hold geometry fixed and shear the UVs. Use both projected UV derivatives independently. Mix two directional responses with warp coverage 0.80 ± 0.20 modulated by the filtered crossing phase. This is a warp-dominant artistic model, not a measured textile. The second direction is no longer forced orthogonal. Under shear, mean response relative to unskewed was 1.0472 CPU and 1.0475 DXR. The 90-degree response ratios were 1.3661 and 1.3665.

For contact-geometry smooth the incident cosine cutoff with x + x² − x³, where x is the saturated geometric cosine divided by the product of the shading cosine and the normal alignment. This bounded masking heuristic retains the sampling PDFs and does not trace an extra ray. It can lose energy on strongly tilted normals and is not a reciprocal microgeometry model. In test_bedroom_weave.py the grazing lamp probe changed from 0.01443 to 0.00341 CPU and 0.01439 to 0.00341 DXR. Flat controls remained unchanged. No measured cloth, Mitsuba or Vulkan comparison.

RTX 4070 Ti DXR 1.2 Release, 1920×1080, 384 spp. Mean absolute display difference vs 79f0352 was 0.324 of 255 across RGB. This includes denoising and path divergence. --final-only omits the unused original scene (9.765 s of the paired run), leaving identical final PFM and PNG bytes. Variant transport took 13.215 s in the pair and 11.531 s alone, single runs with differing background compilation loads. No inference about tracing speed. Separately, clang++ -O3 C++20, 1920×1080 synthetic RGB, six writes per method alternating ABBA, median ofstream PFM time including close 66.50 ms per pixel-loop image vs 19.46 ms per row-buffered image, identical bytes. No disk flush barrier. Issue #52 concerns spectral illuminance and is outside this material comparison.

## Pile geometry, layered return and recessed pads (#75)

    python experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --refined --interior --bevel-dir out/bedroom-rounded-v5 --all .5 --aperture .028 --focus 3.2 --blades 6 --ca .0008 --k1 -.005 --pupil-shift .51 --spherical .14 --spikes .18 --ghost .35 --highlight-rolloff --tone-map aces --spp 32 --passes 12 --seed 42 --bedding --fibers --outside --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --output results/aesthetic/bedroom-dxr-pile-full --clearcoat --weave --glazing --contact --pile --pads --final-only

Append --rr-depth 3 and use another output directory for the faster variant. CPU and inline DXR support woven-pile. GraphicsLab [layered_bsdf.hlsli](https://github.com/lagmajin/GraphicsLab/blob/a0864abcf6f21ec7225782149f6eb34ae5820370/shaders/lib/layered_bsdf.hlsli) separates extinction inside a layer. Here a thin-layer approximation attenuates entry and exit by exp(-tau / cosine), clamping cosine at 0.2. Each extra internal return uses exp(-tau), with a grazing fuzz term. Optical depth is artistic, not measured. No full volume random walk or spatial transmission through cloth. A fixed cloth probe gave pile/body ratios 0.88008 CPU and 0.88011 DXR.

--pile adds 16,000 bent tapered ribbons sampled by triangle area (48,000 triangles). These represent sparse bundles, not individual filaments. They may intersect at folds. --pads trims the bottom of 25 existing metal feet, with recessed 1.6 mm pads inset 4 mm. Floor and foot cover their ends. The mesh preprocessing assumes the original Bedroom topology, metres and identity transforms. Relative to 62cce42 the full-power display RGB mean absolute change was 0.658/255, including sampling changes. Geometry and shading alone increased GPU time from a previous single 7.50 s run to 8.36 s.

Release RTX 4070 Ti, DXR inline, tier 1.2, 1920×1080, 32 spp × 12 seeds 42–53, maximum depth 8. Enabled the existing surface Russian roulette in homogeneous media and resident batches. Medium scattering events continue without roulette. No density grid support. Same new scene for both modes, order off/on/on/off/off/on, dispatch time sums in seconds excluding setup, OIDN and capture.

- Off 8.362, 8.675, 8.253. Depth 3 3.458, 3.429, 4.283. Median reduction 58.6%.
- Last pass only, bounce + shadow rays 423646327 + 317023443 vs 162028446 + 157228754. Primary count unchanged.
- Linear RGB means 0.809513 and 0.809486, paired RMSE 0.05211. Display MAE 0.584/255. Neither is a converged reference. Roulette is opt-in and can increase noise.
- Repeated PFM matches within each mode. CPU Bedroom 96×54, 2 spp, RR depth 3 finite. No Vulkan or Mitsuba comparison.

## Measured felt, lateral transport and paired continuation (#75)

    python experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --refined --interior --bevel-dir out/bedroom-rounded-v5 --all .5 --aperture .028 --focus 3.2 --blades 6 --ca .0008 --k1 -.005 --pupil-shift .51 --spherical .14 --spikes .18 --ghost .35 --highlight-rolloff --tone-map aces --spp 32 --passes 12 --seed 42 --bedding --fibers --outside --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --output results/aesthetic/bedroom-dxr-felt --clearcoat --weave --glazing --contact --pile --pads --final-only --felt diffusion
    python experiments/aesthetic/test_felt.py build/rt_render.exe build-hybrid-preview-dxr/Release/rt_dxr.exe

### What was measured

[EPFL RGL material database](https://rgl.epfl.ch/materials), White acrylic felt (Edukit A4), CC0, [RGB file](https://d38rqfq1h7iukm.cloudfront.net/media/materials/acrylic_felt_white/acrylic_felt_white_rgb.bsdf). The fit script checks the source SHA-256. The BSDF is not required at runtime. To regenerate include/felt_fit.inc from the repository root, save the RGB file under out and run

    uv run --python 3.12 --with mitsuba==3.10.0 --with numpy python experiments/aesthetic/fit_felt.py out/acrylic_felt_white_rgb.bsdf

The Mitsuba 3 measured plugin evaluates the processed fabric measurement. Divide out the outgoing cosine, then fit pi times BRDF to 18 reciprocal features with inverse-brightness weighting. Fit on 30,000 cosine-distributed direction pairs and test on 10,000 held-out directions (cosines >= 0.05, seeds 42 and 43). RGB MAE 0.0311/0.0297/0.0327, RMSE 0.2085/0.1824/0.1589. Sharp grazing peaks are poorly represented. Clamp negative fits to zero and cosines below 0.05 at runtime. No energy normalization guarantee. White satin was rejected after a preliminary polynomial fit missed its narrow peaks. These are fabric measurements, not isolated filaments or the original bed linen.

--felt local uses 45% fitted response and 55% prior directional pile response, both tinted by the printed albedo. --felt diffusion adds nonlocal transport. Both imply --pile. [GraphicsLab's subsurface walk](https://github.com/lagmajin/GraphicsLab/blob/a0864abcf6f21ec7225782149f6eb34ae5820370/shaders/examples/31_generic_path.hlsl#L1796) separates surface and interior returns. For thin cloth we approximate lateral travel on the tangent plane. In backward tracing 32% of queries select a Gaussian-displaced illumination point (2 mm per-axis sigma). Direct shadows and continuation rays use that point. The exit shading frame and print remain fixed. Rejected displacements outside the original face stay local. This costs no internal intersection queries, but limits spread on small triangles. No through-thickness transmission, closed-volume walk or measured spatial profile.

At the split-screen test's shadow columns 33–35 the mean rose from 0 to 0.02606 CPU / 0.02662 DXR. Far shadow stayed below 0.000007. Bedroom local vs diffusion display MAE 0.447/255 includes path noise. Previous 171e1ab vs diffusion MAE 0.770/255. Full images use no thinning. CPU Bedroom smoke 96×54 at 2 spp. Mitsuba is the angular reference only. No Vulkan run.

### Additional DXR budget

[GraphicsLab indirect budgets](https://github.com/lagmajin/GraphicsLab/blob/a0864abcf6f21ec7225782149f6eb34ae5820370/shaders/lib/indirect_budget.hlsli) motivated allocating continuations independently of observed radiance. No temporal reprojection. Append --rr-depth 3 to the above command for the baseline and --rr-depth 3 --half-indirect for the fast mode, changing output directories. Requires even spp and a DXR batch. At a non-delta primary surface keep the direct estimate, choose one sample index per pair by pixel, pair and seed hash, and double its continuation. Exclude this multiplier when computing subsequent survival probabilities. Primary delta events and volume scattering remain unchanged.

RTX 4070 Ti, tier 1.2, inline DXR Release, 1920×1080, 12 × 32 spp, depth 8. Same diffusion scene, order baseline/fast/fast/baseline/baseline/fast. GPU dispatch sums only, seconds 3.651/3.001/2.900/3.639/3.659/2.871. Median 3.651 → 2.900 (20.6% less). Last pass bounce + shadow rays 161491087 + 156871547 → 94085169 + 104797663 (37.5% less). Final repeated PFM identical within each mode. Raw means 0.808274 / 0.808336. Paired linear RMSE 0.05608, display MAE 0.627/255 after OIDN and camera effects. These are differences, not errors against ground truth. Keep opt-in due to higher variance. Issue #52 updated outdoor photometry, outside this experiment.

## Shell transport, measured room finishes and shadow cost (#75)

    python experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --refined --interior --bevel-dir out/bedroom-rounded-v5 --all .5 --aperture .028 --focus 3.2 --blades 6 --ca .0008 --k1 -.005 --pupil-shift .51 --spherical .14 --spikes .18 --ghost .35 --highlight-rolloff --tone-map aces --spp 32 --passes 12 --seed 42 --bedding --fibers --outside --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --output results/aesthetic/bedroom-dxr-shell --clearcoat --weave --glazing --contact --pile --pads --final-only --felt shell --measured-room
    python experiments/aesthetic/test_felt.py build/rt_render.exe build-hybrid-preview-dxr/Release/rt_dxr.exe
    uv run --python 3.12 --with numpy --with mitsuba==3.10.0 python experiments/aesthetic/fit_room.py out/lumber.tgz out/paint.bsdf

### Geometry and optical assumptions

--felt shell builds on the previous diffusion model. On leaving a triangle, project up to 2 mm either side of its plane. Accept only a different triangle sharing two positions within 2 micrometres, matching material and geometric normal cosine above 0.8. Keep the exit shading frame. This crosses one edge, with local fallback for gaps, steep folds or a blocked query.

Following the boundary query in [GraphicsLab](https://github.com/lagmajin/GraphicsLab/blob/a0864abcf6f21ec7225782149f6eb34ae5820370/shaders/examples/31_generic_path.hlsl#L1796), use a separate interval of the random draw for normal-direction rear illumination. Its probability at thickness t metres is 0.24 exp(-200t). Sample a free path before querying, cap at 30 mm and reject self hits closer than 20 micrometres. The first opposite face must have the same material and normal cosine below -0.8. Reorient the view for evaluation on that face. Failed probes stay local. This is a thin-shell approximation with assumed extinction. No refractive random walk. A distinct overlapping fabric with the same material can be mistaken for the far side. Auxiliary intersection queries are included in bounce counts.

512 spp probes, shadow-side mean across a shared edge, previous → shell. CPU 0.000009 → 0.02685, DXR 0 → 0.02659. The gap control remained below 1% of the connected result. A small offset leak was visible in the CPU control. Rear-lit slab means at 1 / 10 / 35 mm were 0.24123 / 0.05741 / 0 CPU and 0.24034 / 0.05757 / 0 DXR. The zero at 35 mm follows the cutoff. CPU Bedroom smoke 96×54, 2 spp. No Vulkan or reference volume validation.

### --measured-room

- [University of Eastern Finland lumber spectra](https://sites.uef.fi/spectral/databases-software/lumber-spectra/) ([ASCII archive](https://cs.uef.fi/pub/color/spectra/lumber/lumber380_2700_1.tar.gz), save as lumber.tgz). Mean 44 branch-free pine spectra in 41 nm bands centered on 610, 550 and 460 nm. Divide by the three-band mean for a relative specular tint and fade to neutral at grazing. No absolute reflectance or full spectral RGB conversion.
- [EPFL RGL](https://rgl.epfl.ch/materials) waterborne 18% gray ceiling paint ([RGB file](https://d38rqfq1h7iukm.cloudfront.net/media/materials/laika_ceiling_paint_18_gray/laika_ceiling_paint_18_gray_rgb.bsdf), save as paint.bsdf). Integrate the measured lobe in Mitsuba over 64×64 directions per incident cosine. Fit a linear directional-hemispherical reflectance with plateau below 0.2. Fit MAE 0.00052/0.00066/0.00059. Transfer 55% of normalized slope to a separable reciprocal lobe on the existing light wall colors. This preserves art direction but does not reproduce the gray sample.

### GPU cost

RTX 4070 Ti, DXR inline tier 1.2, Release, 1920×1080, 12 × 32 spp, seeds 42–53, depth 8. Full comparison vs 944c303 with no thinning, OIDN, same optics and ACES, mean absolute display change 2.608/255. For the speed comparison use the new variant.rt in all runs.

    build-hybrid-preview-dxr/Release/rt_dxr.exe SCENE OUTPUT.pfm 32 42 8 --batch-passes 12 --rr-depth 3 --half-indirect

A uses this command, B appends --coherent-pairs and C appends --coherent-pairs --cost-shadow. B shares the continuation coin per 16×16 tile while retaining per-pixel directions. Its errors can be spatially correlated. C uses contribution divided by square root of estimated cost. The proxy uses emitter base color, cost 1 + 0.5 min(distance,8), threshold 0.20 and survival floor 1/16. Round up to the same 24-bit grid used for inverse probability weighting. No guaranteed per-pixel error bound or calibrated cost model. The earlier version with full panorama lookup and threshold 0.08 went from 3.60 to 3.90 s in one pair despite halving shadow queries.

Dispatch sums A/B/C/C/B/A in ms 3465.75 / 2917.45 / 2961.56 / 2958.85 / 2931.79 / 3463.03. Some background shader compilation. Two trials per mode. B reduced mean GPU time 15.6% vs A. Last pass shadow queries B → C 105007705 → 69277012, down 34.0%, but GPU time increased 1.2%. Bounce counts equal for B/C. Keep C experimental. Display MAE A vs B 0.638/255 and B vs C 0.041/255. Linear RMSE 0.05956 and 0.00099 respectively. Repeated PFMs matched within modes. These differences include sampling noise. Issue #52 updated outdoor calibration, outside this test.

## Following the cloth mesh and compacting DXR inputs (#75)

    python experiments/aesthetic/bedroom_effects.py out/bedroom-hd/bedroom/bedroom.rt --refined --interior --bevel-dir out/bedroom-rounded-v5 --all .5 --aperture .028 --focus 3.2 --blades 6 --ca .0008 --k1 -.005 --pupil-shift .51 --spherical .14 --spikes .18 --ghost .35 --highlight-rolloff --tone-map aces --spp 32 --passes 12 --seed 42 --bedding --fibers --outside --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --output results/aesthetic/bedroom-dxr-walk-indexed --clearcoat --weave --glazing --contact --pile --pads --final-only --felt walk --measured-room --rr-depth 3 --half-indirect --coherent-pairs --dxr-mesh indexed

--felt walk keeps the shell thickness model and replaces the lateral ray probe with a directed walk over up to six edges. At load time, sort edge endpoint pairs on a 0.1 micrometre grid, match only two oppositely wound triangles of one material, and require normal dot > 0.8. Reject open, ambiguous and steep edges. At a crossing rotate the remaining displacement about the shared edge, keeping the exit shading frame. An incomplete walk returns the original hit. Close coincident parts can still weld, and animated or refitted topology needs the adjacency rebuilt. The endpoint pair idea was informed by the latest reference review in docs/sources.json.

DXR packs three signed 21-bit face offsets in two existing words after final ordering. Zero means boundary and the top bit marks a triangle. Offsets outside ±1048575 are treated as boundaries. No new GPU buffer. CPU uses a sparse adjacency map. The 0.6 mm strips in test_felt.py require multiple edge crossings. Single-edge mean 0, walk CPU 0.007584 and DXR 0.007348. Reversing face order reproduced each result. Disconnected sheets remained dark. CPU 96×54, 2 spp smoke and DXR full HD tested. No Vulkan or Mitsuba walk validation.

With a fresh output folder per mode, compare previous --felt shell with --felt walk and --dxr-mesh paired, compact or indexed. All four modes use the same binary, RTX 4070 Ti, Release DXR inline, 1920×1080, 32 spp × 12, depth 8, seeds 42–53, RR 3 and coherent half-indirect. Run forward then reverse. Mean GPU dispatch in seconds and allocation bytes:

| mode | GPU s | input triangles | vertex + index B | triangle BLAS B |
| --- | ---: | ---: | ---: | ---: |
| shell paired | 3.191 | 3095144 | 111425184 | 216497664 |
| walk paired | 3.133 | 3095144 | 111425184 | 216497664 |
| walk compact | 3.083 | 1547674 | 55716264 | 108259584 |
| walk indexed | 3.026 | 1547674 | 29749008 | 83677568 |

The initial unpaired walk dispatch took 4.04 s. Do not infer a cross-build speedup over the previous 2.92 s result. Last-pass bounce counts include cloth queries and dropped from 96934861 to 96175279 with the walk. Indexed geometry preparation averaged 148 ms vs 105 ms paired, GPU AS build 21 vs 92 ms. Different AS layouts can change traversal and edge ties. Indexed vs paired linear MAE 0.000111, max 0.560, 55853 pixels changed. Display MAE 0.0176/255. Full unthinned walk vs shell display MAE 0.045/255. Compact layouts remain opt-in.

## Indirect and visibility budgets (#75)

RTX 4070 Ti, DXR 1.2 inline, Release, Bedroom walk indexed, 1920x1080,
12 passes of 32 spp (42..53), depth 8. Run from the repository root with
a generated walk scene and fresh output directories:

```
python experiments/aesthetic/benchmark_bedroom_budgets.py build-hybrid-preview-dxr/Release/rt_dxr.exe results/aesthetic/bedroom-dxr-walk/variant.rt out/room-budgets
python experiments/aesthetic/test_bedroom_analysis.py
```

All rows use RR from depth 3 and coherent selection. Compare raw linear
RGB against a same-spp unthinned run without RR, not ground truth.
Each row reproduced its PFM values in reverse order.

| indirect | shadow | forward / reverse GPU dispatch ms |
|---|---|---:|
| half | all | 3434.52 / 3153.02 |
| half | cost | 4198.05 / 3022.78 |
| half | tiled cost | 4056.44 / 3097.79 |
| quarter | all | 3553.05 / 2223.75 |
| quarter | cost | 3520.27 / 2876.44 |
| quarter | tiled cost | 3586.62 / 2219.45 |

With full shadows, --quarter-indirect retains one in four eligible
continuations with weight four. Last-pass bounce rays fell from 96,178,006
to 61,871,477 and shadow rays from 105,010,952 to 78,867,118. Mean time
fell 12.3% but the forward run regressed. RGB RMSE rose from 0.05806 to
0.06873. After OIDN and camera processing, mean absolute display change
was 0.719/255, peak 55/255. Keep this opt-in.

Adding --cost-shadow --shadow-tiles shares a scrambled decision variate
per 16x16 tile at each depth. Shadow rays fell further to 54,695,473 but
mean time rose from 2888 to 2903 ms. RMSE was 0.06874. Neighboring
luminance error jumps at tile boundaries averaged 1.00144 times interior
jumps. This cannot exclude spatial artifacts in other views.

## One window as a lighting control (#52)

Following led-research experiment 149 (32d7785), vary lamp70 only.
Keep the other emitters, directions, spectrum, geometry and seeds fixed.

```
python experiments/aesthetic/bedroom_emitter_sweep.py build-hybrid-preview-dxr/Release/rt_dxr.exe results/aesthetic/bedroom-dxr-walk-indexed/variant.rt results/aesthetic/bedroom-dxr-witness --verify
python experiments/aesthetic/bedroom_photometry.py results/aesthetic/bedroom-dxr-walk-quarter out/edge-review --roi 1550 963 80 42 --axis y
```

Interpolate linear endpoint PFMs before tone mapping. This includes
indirect illumination. At 50% a separate render gave RGB MAE 1.60e-8,
max 1.91e-6. Two endpoints suffice for five settings here (three renders
including validation). Changing the sampling distribution may prevent
samplewise agreement. Relative D65 Y ratios for two 80x14 patches under
the right cabinet (x=1550, y=1008 vs 967) were 1.633, 3.556, 4.401,
4.876, 5.180 at 25% steps. These are image contrasts, not lux.
The strongest raw vertical gradient moved from y=1001.5 to 988.5 when
switching half to quarter, while both processed images gave 1001.5.
Noise can change which peak wins. Do not infer shadow motion from that
single statistic. No new Mitsuba or CPU timing comparison in this sweep.

## Can albedo predict expensive indirect paths? (#75, #52)

Use the preceding benchmark command with --albedo, then with --albedo
--albedo-passes 11 and fresh output directories. Same hardware, settings
and unthinned 384 spp comparison. --albedo-budget rotates 1, 2 or 3 slots
per eight using first-hit material Rec.709 Y cutoffs 0.25 and 0.70.
For a fixed sample and k slots, k of eight uniform offsets admit it.
Weight accepted paths by 8/k, cancelling this factor for later roulette.
Samples crossing silhouettes can have different k. This is a heuristic,
not a proof that discarded paths contribute zero.

| mode | spp | dispatch ms forward / reverse | RGB RMSE | bright | other |
|---|---:|---:|---:|---:|---:|
| quarter |384|1858 / 1867|0.06873|0.16309|0.05142|
| albedo |384|2051 / 2052|0.06569|0.16139|0.04741|
| quarter repeat |384|1879 / 1856|0.06873|0.16309|0.05142|
| albedo |352|1876 / 1888|0.06946|0.17332|0.04925|

Reference mean RGB >= 1 covers 8.69% of pixels and 48.9% of quarter
squared error. Equal spp reduces whole-frame RMSE by 4.4% at 10.2%
more GPU time. Last-pass bounce plus shadow counts times passes give
1.689 billion vs 1.682 billion for quarter 384 vs albedo 352 (estimates
excluding primary rays). At this approximate budget bright error rises.
Shared seeds with the reference favor equal pass counts.

Following the regional scoring idea in led-research 432d314 experiment
151, use fixed 80x14 patches at x=1550, y=967/994/1008 (shade, edge,
lit). Quarter RMSE 0.01541/0.03144/0.04091 worsens to
0.01875/0.04433/0.05079 for albedo even at 384 spp. These are screen
regions, not measured solar visibility. Keep this DXR experiment off
by default. No CPU, Mitsuba or temporal solar calibration in this test.

## Independent reference and pilot-guided tiles (#75)

Use the same RTX 4070 Ti Release DXR setup and indexed walk scene above.
In PowerShell, from the root with out/ available and fresh output names:

```powershell
$rt = "build-hybrid-preview-dxr/Release/rt_dxr.exe"
$scene = "results/aesthetic/bedroom-dxr-walk/variant.rt"
& $rt $scene out/independent96.pfm 32 1000 8 --batch-passes 96 --compact-mesh
& $rt $scene out/pilot-full.pfm 8 500 8 --batch-passes 2 --compact-mesh --rr-depth 3
& $rt $scene out/pilot-quarter.pfm 8 500 8 --batch-passes 2 --compact-mesh --rr-depth 3 --quarter-indirect --coherent-pairs
python experiments/aesthetic/indirect_tiles.py out/pilot-full.pfm out/pilot-quarter.pfm out/slots.raw
python experiments/aesthetic/benchmark_bedroom_budgets.py $rt $scene out/guided-bench --indirect-tiles out/slots.raw --reference out/independent96.pfm
& $rt $scene out/guided11.pfm 32 42 8 --batch-passes 11 --compact-mesh --rr-depth 3 --indirect-tiles out/slots.raw --coherent-pairs
```

The 3072 spp unthinned comparison is independent of pilots and production
but has residual noise. Under this reference, previous quarter 384,
albedo 384 and albedo 352 RMSE were 0.08086, 0.07772 and 0.08092.

The two 16 spp pilots share seeds. Their squared difference estimates
sensitivity to indirect thinning, not total variance. Starting with one
slot per tile, assign extra slots by descending estimated MSE reduction
E/(k(k+1)), assuming error E/k for k slots. Clamp generated k to four.
The DXR table is top-down raw8, one byte per 16x16 tile including partial
tiles, mean two, range 1..8. On this frame 3262/2534/1466/898 tiles have
1/2/3/4 slots. A table costs 8160 bytes on disk and 32640 bytes as uints
in the light buffer. Use separate pilot seeds. Recompute for changed
views or lighting. Tile count alone cannot identify a stale table.

| mode | spp | GPU dispatch ms | linear RGB RMSE | bright | cabinet edge |
|---|---:|---:|---:|---:|---:|
| quarter |384|1868 / 1872|0.08086|0.22654|0.02958|
| guided |384|1968 / 1971|0.07473|0.21163|0.03753|
| guided |352|1800 (single)|0.07796| - |0.03799|

At 384 spp last-pass bounce plus shadow rays rose from 140,738,595 to
146,724,478 despite the same mean slots. Different surfaces incur
different costs. Replayed raw frames matched within each mode. The
processed 384 spp images differ by 0.784/255 MAE, peak 46/255. For 352
spp the last pass used 146,718,038 rays excluding primaries. Dispatch
alone saved about 70 ms, but both pilot dispatches cost 234+83 ms.
Even ignoring CPU allocation, startup, file I/O and AS builds, a single
image costs more. Five uses would amortize pilots only if those times
hold and the same table remains appropriate. No demonstrated end-to-end
speedup. The cabinet edge regressed, so keep this DXR path opt-in.
CPU and Mitsuba were not retested for the new GPU sampling policy.

## Single-pilot contrast allocation (#75)

Reuse only the quarter 16 spp pilot (500..501), with no full pilot.
Use the independent 3072 spp reference and the same DXR Release RTX
4070 Ti settings as above. Run with fresh outputs:

```powershell
python experiments/aesthetic/indirect_tiles.py out/pilot-quarter.pfm out/single.raw
foreach ($seed in 42,142,242) {
    python experiments/aesthetic/benchmark_bedroom_budgets.py $rt $scene "out/single11-$seed" --indirect-tiles out/single.raw --reference out/independent96.pfm --guided-passes 11 --seed $seed
}
```

Average luminance in 4x4 blocks. For each 16x16 tile let m and s be
the mean and population standard deviation of those block means, and
M the median positive tile mean. Feed min(m/M,3) + 12 min(s/(m+0.15 M),0.8)^2
into the existing marginal allocation. This prioritizes contrast even
on dim surfaces. It cannot separate edges, texture and noise. The
thresholds are heuristic and were developed on this view. Counts for
one through four slots were 1510, 5491, 808 and 351.

| starting seed | fixed 384 RGB RMSE | guided 352 RGB RMSE | fixed edge | guided edge |
|---|---:|---:|---:|---:|
|42|0.08086|0.07983|0.02958|0.02733|
|142|0.07986|0.08000|0.03169|0.02986|
|242|0.08121|0.08046|0.03119|0.02961|

Mean edge RMSE fell 6.1% but the shade and lit patches on either side
worsened (0.01519 to 0.01615 and 0.03889 to 0.04171). Whole-frame mean
RMSE fell only 0.7%. Keep opt-in. At equal 384 spp with seed 42, guided
RGB and edge RMSE were 0.07652 and 0.02578. Each mode reproduced the
same pixels in reverse execution order. The 352 spp seed 42 transport
PFM matched the full HD camera pipeline input exactly.

Mean dispatch across six runs per mode fell from 1874.5 to 1733.4 ms.
The single pilot took 83.4 ms vs 317.6 ms for both (one measurement).
Adding that pilot leaves about 58 ms of dispatch savings. A separate
warm Python run took median 26 ms to read the pilot and 22 ms to
allocate (five runs after warmup). This excludes process launch,
additional scene preparation, readback and disk writes. End-to-end
savings remain unproven. No new CPU or Mitsuba rendering tests.

## GPU-resident pilot and local slot exchange (#75)

Use the same independent 3072 spp reference and Release RTX 4070 Ti DXR
Bedroom walk scene as above. No intermediate files are needed by the
new mode. Example with the preceding PowerShell variables:

```powershell
foreach ($seed in 42,142,242) {
    python experiments/aesthetic/benchmark_bedroom_budgets.py $rt $scene "out/gpu-$seed" --gpu-tiles --reference out/independent96.pfm --guided-passes 11 --seed $seed
}
```

--gpu-tiles launches a 16 spp quarter pilot (production seed with bit
31 flipped) on the existing AS before the first pass. A compute dispatch
reads the pilot, writing one float4 per tile beyond the beauty plane
(130,560 extra bytes at 1920x1080). UAV barriers order both stages.
The regular readback excludes the table. The pilot is overwritten and
never averaged into the image. Reported dispatch time includes both
extra stages. Ray counters still represent only the last production pass.

Each group compares up to 16 tiles scattered across a 4x4 screen grid.
Use the single-pilot score with the local upper median as scale. Start
with two slots per tile. Moving one slot from low to high reduces the
E/k estimate only if high > 3 low. Exclude donors whose block deviation
exceeds 0.2 times (mean + 0.05 scale). Each tile participates once at
most. The count is conserved even at partial groups, but actual ray
cost and image error need not be. This differs from global CPU sorting.
At seed 42 adjacent grouping gave cabinet edge RMSE 0.03668, scattered
grouping 0.03794 and protecting donors 0.03128. This is scene tuning.

| mean over three seeds | fixed 384 spp | GPU pilot + 352 spp |
|---|---:|---:|
| GPU dispatch ms |1935.9|1809.9|
| process start through PFM and metadata ms |4899.0|4725.0|
| linear RGB RMSE |0.08064|0.08174|
| shade / edge / lit RMSE |0.01519 / 0.03082 / 0.03889|0.01397 / 0.03219 / 0.04171|

Forward and reverse timing per seed, identical replays. At seed 42 the
camera pipeline read the identical transport PFM. Process timing excludes
the Python scene authoring, OIDN and optics stages. A separate ordered
file / GPU / GPU / file comparison at 352 spp seed 42 took 7.936 / 4.686 /
4.774 / 8.020 seconds. File runs regenerated the previous 8 spp x 2
quarter pilot at seed 500 and ran indirect_tiles.py before launching
the renderer again. Preparation alone took 3.196 and 3.367 seconds.
The 40.7% saving applies to rebuilding this file workflow each time.
Reusing an existing table avoids that cost. Against fixed sampling,
wall time fell 3.6% with 1.4% higher whole-frame RMSE and 4.5% higher
edge RMSE. Keep opt-in. No new CPU, Mitsuba or Vulkan comparison.

## Large OBJ loading with stable triangle order

Bedroom walk includes 71 OBJ references. The carpet alone accounts for
132.8 MB of about 180 MB of OBJ source. The CPU loader now scans eligible
4–192 MiB triangle lists once, storing byte lengths and restarting byte
offsets at field boundaries and every 4096 records. The carpet has 3.45
million records. One-byte lengths use 3.45 MB of payload vs 13.8 MB for
a hypothetical uint32 offset per record, before block metadata and vector
capacity. The old streaming loader had no such index. This trades temporary
RAM for parallel parsing. Full file bytes and attribute arrays also reside
in memory during parsing.

Reuse the scalar corner and triangle code. Up to eight workers decode
disjoint rows, synchronizing before faces. Compact degenerates in source
order, then number lights. Attribute definitions after faces, comments,
material switches, long lines (>255 bytes including newline), polygons
and unsupported layouts retry the streaming parser. Bad input can cost
an extra parse. A malformed last face, overflow fallback, negative indices,
UVs, normals, transformed emitters and stable compaction are exercised in
obj_loader. This path does not cache across scene loads.

Release, i7-13700KF, RTX 4070 Ti DXR, indexed Bedroom, 1920x1080. Save
the prior executable (8859099), rebuild rt_dxr, and alternate old/new
in A B B A A B order, using the same shader binaries and scene:

```
rt_dxr results/aesthetic/bedroom-dxr-walk/variant.rt frame.pfm 32 42 8 --batch-passes 12 --compact-mesh --rr-depth 3 --quarter-indirect --coherent-pairs
```

| median of three | streaming | parallel |
|---|---:|---:|
| scene_load_ms (CPU) |1483.7|865.5|
| GPU dispatch ms |1894.0|1893.4|
| process through PFM output ms |4872.5|4313.6|

Scene load fell 41.7%, process time 11.5%. First baseline launch took
7479 ms. No cache flush. All six PFM files matched byte for byte, as did
the pre/post full HD OIDN and camera PNG. A separate 1 spp depth-2 run
per version observed process peak working sets of 1863.9 and 1864.4 MiB.
This process peak does not isolate parser memory. No CPU path-tracing
timing, GPU traversal speedup, or new Mitsuba comparison claimed.

## Read a DXR batch once with --gpu-sum

An opt-in compute dispatch accumulates the float RGB of each pass in
order into a separate double3 UAV. It runs after the beauty dispatch,
never on the tile pilot. The CPU divides the final sum exactly as before.
This requires shader FP64 support. Each pass still submits separately,
waits on a fence and checks traversal counters. Only the last submission
copies image data to the host. Counters and timestamps are excluded
from batch_readback_bytes, which counts requested image copy bytes,
not hardware bus traffic.

With the same independent reference and indexed walk scene:

```powershell
foreach ($seed in 42,142,242) {
    python experiments/aesthetic/benchmark_bedroom_budgets.py $rt $scene "out/sums-$seed" --compare-sums --reference out/independent96.pfm --seed $seed
}
```

Release RTX 4070 Ti, i7-13700KF, 1920x1080, fixed quarter, 12 x 32 spp,
depth 8, RR 3. CPU/GPU/GPU/CPU order per seed, six runs per mode.

| metric | CPU sum | GPU sum |
|---|---:|---:|
| image copy bytes |398131200|49766400|
| mean dispatch ms |1887.6|1893.9|
| mean process ms |4267.5|4195.5|
| median process ms |4284.0|4149.0|

The extra 49,766,400-byte device buffer and 12 accumulation dispatches
trade GPU work for 87.5% fewer image copy bytes. Process mean improved
1.7%, with overlapping ranges and one slower GPU run. Wall measurements
include startup through PFM and metadata, excluding optics and denoising.
All four PFMs per seed were byte-identical. The seed 42 full HD camera
PNG also matched. An odd three-pass 13x9 test combines GPU tiles and
GPU sums. These checks do not guarantee identical behavior for subnormal
inputs or other hardware. No CPU integrator or Mitsuba comparison here.

## Dense cloth and touching sheets (#75)

The six-edge cutoff darkened the same planar fabric when its strips
were refined. The CPU and DXR felt-walk paths now allow 48 crossings.
Carry the previous normal and rotate on arrival. A successful k-edge
walk evaluates k+1 triangle normals inside the walker instead of 2k+1
in the old source. This count excludes the caller and compiler
optimizations. Additional crossings can increase total work. Immediate
recrossing, exhausted budgets and missing edges leave the original hit
unchanged. Include the scene object name in adjacency keys so touching
panels can be separated even when their material and endpoints match.
Unnamed or identically named coincident sheets can still weld.

Release CPU and RTX 4070 Ti DXR. Run test_felt.py with each executable,
adding --preview probe.png to one run. Preview rows show a shared name
across files, distinct object names, 0.6 mm and 0.2 mm strips at the
same exposure. Mean linear RGB in the 64x16 shadow test, 512 spp,
seed 42, depth 2, columns [35,38) for strips and [33,36) for contacts:

| case | CPU before / after | DXR before / after |
|---|---|---|
| 0.6 mm |0.00758 / 0.02013|0.00735 / 0.02015|
| 0.2 mm |0 / 0.01908|0 / 0.01967|
| distinct objects |0.02685 / 0.000009|0.02659 / 0|
| shared name |0.02685 / 0.02685|0.02659 / 0.02659|

Reversing face order reproduced both strip means. obj_loader also
checks a 30-degree hinge in both directions and 48 vs 49 crossings.
The residual CPU signal is consistent with the local shadow-offset
control. A bounded random displacement remains an approximation.

Bedroom DXR 1920x1080 indexed walk, 12 x 32 spp, seed 42, depth 8,
RR 3, quarter, coherent pairs, GPU sum, OIDN and optics. Compared with
6a2fb61 only 7 raw pixels changed (peak channel difference 0.0001251)
and 10 displayed pixels changed by at most one code value. Final-pass
bounce and shadow counts remained 61,871,477 and 78,867,118. No timing
claim or new Mitsuba comparison. Test the targeted probes to see the
effect, since the room has few affected paths.

## Rear-face eligibility and object boundaries (#75)

Both felt-shell and felt-walk require matching scene object names when
choosing a rear surface. The shell's one-edge probe now checks names too.
A nearest hit on another object blocks the probe. An unnamed or reused
name still cannot distinguish separate pieces. DXR only adds the identity
table for scenes with a shell/walk material spanning multiple names.
The table uses one 32-bit word per quad/triangle after face ordering,
plus up to 2047 padding words and a temporary source index per face.

Skip the rear query when every non-spherical face using the material
projects above 0.51 onto one common signed coordinate axis. For unit
normals with projection above 0.5 the pairwise dot exceeds -0.5,
so the required dot below -0.8 is impossible in exact arithmetic.
The guard rejects extreme scales and nearly parallel edge vectors.
This is a conservative static scene test, not a general FP32 proof.
Reclassify after changing geometry or material assignments.

Release i7-13700KF CPU and RTX 4070 Ti DXR, test_felt.py, 64x16, 512 spp,
seed 42, depth 2. A control quad facing backwards at 100 mm disables
the bound outside the 30 mm probe range. Both versions of the scene
gave identical pixel arrays on each backend.

| bounce counter including rear probes | control | single sheet |
|---|---:|---:|
| CPU |649738|524288|
| DXR |649647|524288|

A 1 mm slab with the same name transmitted mean RGB 0.24123 CPU and
0.24034 DXR. Splitting the names gave zero on both, including when a
shared material needed a GPU identity table. Compact-mesh tests retain
transmission for a matching pair with another named face nearby.

Bedroom DXR, same indexed 384 spp GPU-sum settings as the preceding test.
Transport PFM and final PNG were byte-identical. The final pass still
used 61,871,477 bounce and 78,867,118 shadow rays. This material-level
test does not remove rays for the folded bedding. No speedup claim,
new Mitsuba comparison or Vulkan test.

## Local rear distances for folded bedding (#75)

Enable with the scene directive `cloth-rear-bounds on` (default off)
or add --cloth-rear-bounds to the Bedroom --felt walk or shell command.
For materials failing the global normal test build a temporary BVH over
non-spherical faces of the material. Ignore different objects and
subtrees certified by a shared signed normal axis. A gap between
axis-aligned boxes on any one axis bounds the distance between all
points of the two faces from below. Subtract 0.1 mm plus a coordinate
margin, round down to mm and saturate at 31. A zero bound, exhausted
128-node search or uncertain source normal retains ordinary tracing.
Only skip when the sampled Beer free path (capped at 30 mm) is strictly
shorter. The real-arithmetic box bound is distinct from the heuristic
FP32 margin. Recompute after scene changes. Up to eight CPU workers
query independent faces. The DXR identity word reserves five low bits
for distance. Nonzero bounds on 49,889 faces used a 6,190,288-byte GPU
table excluding padding, plus temporary CPU structures.

Reproduce on the indexed Bedroom walk scene twice with only that
directive toggled. Use 32 spp, seeds 42, 142 and 242, depth 8,
--batch-passes 12 --compact-mesh --rr-depth 3 --quarter-indirect
--coherent-pairs --gpu-sum. Release RTX 4070 Ti and i7-13700KF,
1920x1080, off/on then on/off then off/on. Means over three seeds:

| metric | off | on |
|---|---:|---:|
| last-pass bounce incl. probes |61,874,484|61,292,080|
| last-pass shadow |78,868,253|78,868,253|
| GPU dispatch ms |1910.8|1874.2|
| CPU scene load ms |863.0|963.0|
| process through PFM ms |4201.5|4264.3|

The 0.94% reduction in the bounce counter did not pay for preprocessing
in these single renders. Dispatch timing is a small sample. All three
pairs matched byte-for-byte in linear PFM, and seed 42 also matched
after OIDN and camera processing. The 64x16 slab test at 512 spp depth
2 showed identical arrays at 1, 10 and 35 mm. At 10 mm CPU bounce
counts went from 648463 to 543867, DXR from 648339 to 543847.
No new Vulkan or Mitsuba measurements.

## Sparse rear tables and persistent reuse (#75)

Use --cloth-cache out/bedroom-cloth-cache with --felt walk in
bedroom_effects.py. This enables local bounds. For direct CPU or DXR
runs, set RT_CLOTH_CACHE to a trusted local directory and include
`cloth-rear-bounds on` in the scene. Without the environment variable,
bounds are recomputed as before. No scene-controlled output path.

The directory fingerprint selects a candidate only. Compare all eligible
faces in order (native double geometry after transforms, shape, material
index, style and object name) byte-for-byte. Non-cloth primitive indices
can change. Cache hits scatter distances into the current primitive order.
The versioned cache contains geometry, so keep it private. A checksum
detects accidental corruption, not malicious edits. Unsupported sizes,
unavailable storage, truncated or invalid entries fall back to computation.
Existing entries are never replaced. Remove a damaged entry manually to
cache it again. No automatic eviction. The first write contains 7,972,997
bytes for this Bedroom. Bump the version for changes to the bound rules.

The DXR directory indexes 256 final face slots per page. Empty pages need
just their zero directory word. Distances without nonzero object IDs pack
four per word. Other pages retain all identity bits. On Bedroom the table
including directory but excluding alignment fell from 6,190,288 to 100,216
bytes (98.38% less payload). This does not measure total VRAM. The extra
lookup may cost time on dense scenes.

Release i7-13700KF and RTX 4070 Ti, same 384 spp full HD DXR settings as
above, seeds 42/142/242, uncached/warm then warm/uncached then uncached/warm.
Both use sparse tables. The warm directory was populated by a prior render.

| mean ms | recompute | warm cache |
|---|---:|---:|
| scene load |951.3|903.8|
| GPU dispatch |1891.0|1882.2|
| process through PFM |4213.9|4150.3|

All six PFMs matched their corresponding dense-table references byte for
byte. Seed 42 also matched after camera processing. Small sample, no GPU
speedup claim. Run experiments/aesthetic/test_cloth_cache.py with the CPU
and DXR executables for page boundaries, camera reuse, geometry and object
invalidation, and corrupt-entry fallback. No new Vulkan or Mitsuba tests.

### Reuse triangle adjacency on subsequent renders

With the same --cloth-cache option, v2 stores felt-walk triangle links
alongside the rear distances. Keep the cache local and trusted. The v1
directory remains untouched. Include even globally one-sided walk triangles
because they still have seams. Store indices relative to the ordered cloth
subset so unrelated faces can move. Each side takes one byte for boundaries
or offsets through ±127 and four otherwise. Validate reciprocal links before
publishing the table in memory. This avoids sorting edges on a hit but still
requires key construction, file validation and a map rebuild. First use adds
serialization and a temporary scene-sized index. Bedroom files grew from
7,972,997 to 8,309,075 bytes (+4.22%).

Same Release hardware and 1920×1080 DXR setup as above, 12×32 spp, indexed
mesh, RR3, depth 8, coherent pairs, quarter indirect and GPU sum. Compare
warm 9260dfb with warm v2 in alternating order. Times in ms.

| seed | v1 scene load | v2 scene load | v1 GPU dispatch | v2 GPU dispatch |
|---|---:|---:|---:|---:|
|42|885.1|833.9|1911.3|1815.4|
|142|904.8|831.8|1869.6|1820.8|
|242|887.6|837.2|1825.9|1875.4|

Mean load 892.5 → 834.3 ms (6.52% less). Median process through PFM
4184 → 4046 ms, with a 6300 ms first v1 outlier. No inference about GPU
speed or fewer rays. Per-seed PFM bytes and bounce/shadow counts matched.
Seed 42 final PNG also matched v1 on both cold and warm v2. CPU and DXR
test_cloth_cache.py covers non-cloth insertion, separate objects and
long links. Vulkan and Mitsuba not remeasured. Issue #52's linear lighting
mix study concerns exposure analysis and was deferred for this cache test.

### Plane separation for tilted cloth

Extend the GraphicsLab-inspired rear query above with a conservative skip
in the spirit of provable-skips. With cloth-rear-bounds enabled, project
each candidate polygon onto the unit normal of the source. Distance from
zero to the resulting signed interval bounds the distance to the source
plane from below. Take the maximum with the existing box separation.
Include the fourth corner for quads. For well-conditioned pairs also
ignore normal dots above -0.7 given the -0.8 acceptance cutoff. The
existing numeric guard and downward mm rounding remain. This is a
real-arithmetic argument with practical FP margins, not a formal FP32
guarantee. Cache v3 rebuilds once. More CPU work and one extra normal
per face during construction, no change to the shader or per-ray work.

Repeat the preceding warm DXR experiment against 7bf649a on RTX 4070 Ti
at full HD, 384 spp. Columns count bounce rays including auxiliary probes.

| seed | previous | projected | removed | previous GPU ms | projected GPU ms |
|---|---:|---:|---:|---:|---:|
|42|61288909|61196303|92606|1979.8|1864.8|
|142|61294554|61201954|92600|1866.8|1874.6|
|242|61292776|61199795|92981|1825.5|1832.5|

92,729 fewer in the final 32 spp pass on average (0.151% of bounce count). No shadow
count change. Nonzero faces 49,889 → 68,711, sparse table 100,216 →
113,528 bytes. PFMs identical by seed and seed 42 final PNG identical.
Two dispatches were slightly slower. No demonstrated time gain. Keep
opt-in. CPU geometry tests cover tilted slabs, crossing planes, the
fourth quad corner and perpendicular normals. No new Mitsuba or Vulkan
comparison. Issue #52's HDR region tolerance is independent of this
byte-exact comparison and deferred.

### Full batch counters and wave aggregation

Correction for fc6c644 above. Unprefixed counters report the last pass
only. With multiple passes and stats enabled, batch_totals_valid now
indicates 64-bit CPU sums of the four existing 32-bit per-pass counters
(batch_shadow_rays, batch_bounce_rays, batch_zero_skipped and
batch_bounded_skipped). The GPU readback already checks traversal errors
each pass. No extra transfer. A sum cannot recover a per-pass overflow.

Use --batch-stats pixel (default), wave or off in bedroom_effects.py,
corresponding to ordinary rt_dxr, --wave-stats or --no-stats. Wave sums
integer counters and reduces maximum omitted bound before atomics.
Disabling stats does not remove shader code. On 13×9 test_felt.py checks
three passes against separate seeds and tests a GPU tile pilot separately.

Repeat the preceding Full HD experiment (same hardware, settings, seeds).
For this paired measurement the same executable read the original v2
table from an isolated copy with its version tag updated to v3 after
checking geometry equality. Original caches untouched. Last-pass counts
agreed with the original runs. Rotate column order ABC, BCA, CAB.
A uses v2 pixel counters, B v3 wave, C v3 pixel.

| seed | A batch bounce | B and C batch bounce | A GPU ms | B GPU ms | C GPU ms |
|---|---:|---:|---:|---:|---:|
|42|735529921|734420418|1832.7|1818.8|1831.2|
|142|735574965|734467355|1823.3|1817.7|1826.0|
|242|735548919|734437379|1830.5|1819.1|1825.2|

Mean reduction 1,109,551 bounce rays per 384 spp frame. All shadow
counts and per-seed PFM bytes matched. A separate pixel/wave/off run
gave matching images but variable timing (1810–3296 ms), so retain
pixel as default. Seed 42 wave final PNG matched. DXR only, no new
CPU, Vulkan or Mitsuba comparison. Issue #52's gloss/illuminance
proposal needs a lighting experiment separate from this counter audit.

### Cost-weighted shadow thresholds

Use --cost-shadow --cost-shadow-tau 0.8 in rt_dxr batches or
bedroom_effects.py. The default with --cost-shadow stays 0.20.
This varies the existing distance-weighted estimator's threshold,
retaining its survival floor of 1/16 and reciprocal weighting.
Only use it to experiment with stochastic error. No change to light
transport when disabled. To replay one seed in forward/reverse order:

    python experiments/aesthetic/benchmark_bedroom_budgets.py build-hybrid-preview-dxr/Release/rt_dxr.exe results/aesthetic/bedroom-dxr-walk-localbounds/variant.rt out/shadow-check --shadow-sweep --seed 42

Release RTX 4070 Ti, Bedroom 1920×1080, 12×32 spp, depth 8, RR3,
indexed mesh, quarter indirect, coherent pairs, FP64 GPU sum, v3 warm
cloth bounds. Rotate the four rows by one per seed (42/142/242/342).
Mean total shadow queries and GPU ms, mean paired linear RGB RMSE
against the same seed's full shadows, not converged ground truth.

| threshold | rays | saved | GPU ms | RMSE |
|---|---:|---:|---:|---:|
| off | 946450139 | 0% |1826.1|0|
| 0.05 |799798453|15.49%|1907.5|0.000197|
| 0.20 |656296518|30.66%|1901.4|0.000811|
| 0.80 |398305283|57.92%|1863.4|0.004219|

With --shadow-tiles at 0.80 in a separate alternating paired run,
398301024 vs 946450139 rays, 1877.5 vs 1822.2 ms, RMSE 0.003888.
The same paths continued in all cases by bounce count. Every tested
threshold was slower on every seed. Branch divergence and extra math
are plausible costs, not isolated measurements. Keep full shadows.
Seed 42 at 0.80 without tiles gave final PNG RGB MAE 0.136/255 and
max 8/255 after OIDN and camera processing. DXR only. No CPU, Mitsuba
or Vulkan comparison. Issue #52 normal perturbation tests need a
separate lighting setup and were deferred.

### Compile out density grid traversal for uniform air

Add --uniform-volume to rt_dxr for a homogeneous medium or to
bedroom_effects.py with DXR and positive air (transport variant only).
A density grid or missing medium is rejected. Generic rendering already
skips the grid at runtime. The dedicated binary also omits that branch
and its grid loop at compile time. Both use the same analytic interval
and free path. Two additional cs_6_5 -O3 binaries cost 268,816 bytes on
disk. Bedroom uses the textured one, 151,752 → 139,096 DXIL bytes.
This does not measure native GPU instructions or VRAM.

Repeat the full-shadow configuration above with the same 4 seeds and
hardware. Alternate generic first and specialized first, then invert
order on the second run. GPU dispatch ms for all 12 passes.

| seed | generic | dedicated | generic repeat | dedicated repeat |
|---|---:|---:|---:|---:|
|42|1995.1|1953.3|1826.0|1841.4|
|142|1822.9|1858.4|1816.0|1857.0|
|242|2127.5|1870.0|1826.9|1846.5|
|342|1831.7|1841.7|1822.1|1847.2|

Mean 1883.5 → 1864.4 but median 1826.5 → 1852.1. Six of eight pairs
slower including every repeat. Retain generic default. All PFM pairs
matched byte for byte, as did batch shadow and bounce counts. Seed 42
also matched the previous final PNG. test_felt.py checks untextured
absorption, scattering and both, plus rejection of invalid medium
configurations. No new CPU, Mitsuba or Vulkan measurements. Issue #52
occluder isolation concerns a separate geometry and lighting experiment.

### Group short GPU-summed passes into one submission

With --gpu-sum, pass --submit-passes 1..4 to rt_dxr or bedroom_effects.py.
Default 1. The setup pass stays separate. Subsequent passes share an
allocator reset, submission and fence wait per group. Retain 28 bytes of
counters and 24 bytes of timestamps per slot (+156 bytes for four before
allocation alignment). Resolve queries before reusing them. Preserve seed
order, UAV barriers, per-pass error checking and last-pass counters.
Errors surface at the end of the group. Avoid long groups on watchdog
limited devices. batch_tail_submissions excludes setup. batch_tail_ms is
host elapsed time after the setup submission and timing readout, including
first-pass accounting, all remaining submissions and their waits, before
final image processing. It overlaps GPU dispatch timing.

Release DXR RTX 4070 Ti. Use test_felt.SCENE formatted with felt-local
and size 64 48, 8 spp depth 4, 65 passes, GPU sum, seeds 42..47,
alternating 1/4 then 4/1. Tail submissions 64 → 16, median tail
9.5175 → 6.71675 ms (29.4% less), all six paired PFMs identical.

Bedroom 1920×1080, full shadows, generic medium, 12×32 spp, rest as above.
Tail submissions 11 → 3. Host tail times in ms, alternating order.

| seed | one | four |
|---|---:|---:|
|42|1793.8|2062.8|
|142|2120.6|2124.7|
|242|2135.1|1669.2|
|342|1669.2|1663.9|

Means 1929.7 → 1880.2 ms, two slower pairs. No reliable Full HD speed
gain. Identical PFMs, batch and final bounce/shadow counts, and seed 42
final PNG. test_felt.py checks partial groups, GPU pilot, wave counters
and invalid combinations. No CPU, Mitsuba or Vulkan changes or retest.

### Sparse inverse face maps and unnamed object output

Use 256-entry pages indexed by original primitive number for the temporary
cloth remap in cache serialization and DXR face packing. Allocate a page
only on the first assignment. Release the DXR map after Morton remapping
and adjacency encoding. The optional rear-distance GPU table is separate.
The reviewed source revision is in docs/sources.json. The independent
indexing idea applies here, while iterative solver truncation and issue
#52 sensor offsets do not change this exact mapping.

Release i7-13700KF, RTX 4070 Ti, same Bedroom 1080p 384 spp full-shadow
configuration, alternating old/new order. 1,547,572 primitives, DXR map
6,046 directory pointers and 352 populated pages = 408,816 payload bytes
excluding allocator overhead. The old DXR hash table was not profiled.
Cache serialization formerly allocated 6,190,288 bytes for dense indices.
On uniformly scattered cloth the new pages can cost more. Cold v3 cache
file byte-identical. geometry_ms includes face/index generation and slot
insertion but excludes later adjacency lookup and release.

A second experiment held the new map fixed and grouped unnamed JSON
primitive_objects into blocks of 4096. Same serialized array (verified
bytewise), 378 block writes in this scene. No reduction in file size.
Process timing includes startup through exit and is not a GPU timer.

| seed | hash geometry ms | paged ms | individual output process ms | grouped process ms |
|---|---:|---:|---:|---:|
|42|154.3|143.0|6229.0|3925.6|
|142|147.5|143.5|4002.5|3889.7|
|242|144.8|141.1|3991.5|3857.0|
|342|143.7|140.4|4012.2|3852.9|

Mean geometry 147.56 → 142.00 ms. Median process 4007.34 → 3873.38 ms,
including a slow first launch. No GPU speed claim. All paired PFM files
and seed 42 final PNG matched. obj_loader and CPU/DXR test_cloth_cache.py
cover page boundaries, reordered IDs and mixed named/unnamed faces.
No new Vulkan or Mitsuba measurements.

### Control the cloth crossing limit on very fine meshes

CPU and DXR accept the scene directive `cloth-walk-edges 160` (1..256,
default 48). Use `--felt walk --cloth-walk-edges 160` with the Bedroom
wrapper. This changes the traversal budget, not connectivity or cached
geometry. DXR packs the override above the finish byte. Zero high bits
preserve the old default. A failed walk still restores the starting hit.
A higher limit can increase traversal and wave divergence.

Repeat the 64×16 split-light test above with 0.08 mm strips (600
triangles, each strip split diagonally). At 48 crossings the transverse
reach near the middle is about 1.92 mm, comparable to the 2 mm Gaussian
sigma. At 160 it is about 6.4 mm. These are mesh-dependent estimates.
Mean linear RGB, columns [35,38), seed 42, depth 2, 512 spp:

| backend | 48 | 160 | 256 | 0.6 mm at 48 |
|---|---:|---:|---:|---:|
| CPU |0.007257|0.019747|0.019780|0.020131|
| DXR |0.007175|0.019778|0.019833|0.020150|

The last three rows of test_felt.py --preview show 48, 160 and 256 on
the finest mesh. The coarse strip is a consistency check, not a physical
reference. Object boundaries, steep folds and exhausted budgets remain
limitations. obj_loader checks the exact 49th crossing. test_cloth_cache.py
checks reuse when the limit changes.

Release RTX 4070 Ti, Bedroom 1920×1080, seed 42, same full-shadow setup,
12×32 spp, generic medium, single-pass submissions, warm cloth cache.
Both 48 and 160 matched the previous default PFM and final PNG byte for
byte (734420418 bounce and 946442952 shadow queries). Dispatch 1931.8
and 1855.1 ms respectively, single observations with no speed claim.
Keep 48 by default. No Vulkan or Mitsuba test. Issue #52's directional
sensor interpolation is unrelated to this mesh-resolution test.

### Automatic edge budgets for fine cloth

Set `cloth-walk-edges auto` or use `--felt walk --cloth-walk-edges auto`
in bedroom_effects.py. Default remains fixed 48. After adjacency creation
or cache restore, traverse each connected sheet separately. For total
shared edge length L (count each pair once) and area A, use
clamp(ceil(0.0064 L/A),48,256) in metre units. The 6.4 mm distance is
3.2 times the displacement sigma. Use the largest component estimate for
each material on CPU and DXR. cloth_walk_auto identifies this setting and
cloth_walk_edges reports the scene maximum. The density calculation
doubles both L and A to avoid duplicate-edge bookkeeping.

This is a cost/quality heuristic, not a bound. A local dense patch can
still be diluted by a coarse region of the same connected sheet, and
crossing counts depend on direction. Preprocessing scans the primitives,
uses a visited bit per primitive plus a temporary stack and traverses the
adjacency graph. No new ray queries or shader binary are required.

The preceding 0.08 mm test chose 160, matching the explicit 160 image
exactly on each backend. obj_loader tests a disconnected fine patch
sharing a coarse material (256), an independent material (160) and
fixed override. test_cloth_cache.py verifies warm reuse at 48.
Bedroom DXR Release RTX 4070 Ti 1080p 384 spp, same seed 42 and settings
as above, warm cache, chose 48. PFM and PNG hashes matched fixed 48.
Load 1029.1 ms, dispatch 1857.6 ms, one observation only. No speed
claim or new Mitsuba/Vulkan run. Issue #52's directional illumination
decomposition concerns a separate lighting experiment.

### Keep dense cloth patches from being diluted by a coarse extension

Reproduce with test_felt.py. Append a single 88 mm strip (two triangles)
to the 300 connected 0.08 mm strips above, beyond the view. Neither the
light nor the camera changes. In 2d0b0c0 the automatic limit falls from
160 to 48. For auto only, keep the whole-sheet estimate and mark faces
whose shared edge length divided by twice their area exceeds 48/0.0064
per metre. Traverse each connected marked patch with more than 48 faces,
counting only edges internal to the patch. Raise the material limit if
the patch estimate is higher. The 48-face filter avoids reacting to a
short run of slivers. It is a heuristic, not a proof of sufficient reach.

Release 64×16, 512 spp, seed 42, depth 2, columns [35,38), mean linear RGB.
Same mixed OBJ before and after. Each new PFM matches that backend's
previous explicit 160 result byte for byte.

| backend | previous auto (48) | local auto (160) |
|---|---:|---:|
| CPU |0.007257|0.019747|
| DXR |0.007175|0.019778|

This adds one bit per scene primitive and a list of marked indices during
automatic setup. Sparse marks or many density transitions can still split
a long path into short patches. An increase affects all sheets sharing
the material. Fixed limits bypass the analysis. obj_loader checks an
attached coarse extension and a 48-face negative control.

Bedroom RTX 4070 Ti 1920×1080 with the preceding settings and warm cache
remained at 48. Previous PFM and final PNG matched exactly. Load 948.7 ms,
GPU dispatch 1870.0 ms (one observation, no speed claim). No new Vulkan
or Mitsuba test. No updated research proposals during this experiment.

### Reuse automatic cloth limits across renders

Combine --felt walk --cloth-walk-edges auto --cloth-cache DIR. A valid
v3 geometry and adjacency entry can acquire a walk-v1/limits.bin file
without changing bounds.bin. CPU and DXR use one byte per participating
walk material in first triangle order, encoding 48..256 as 0..208, plus
an eight-byte checksum tied to the parent fingerprint. The directory is
trusted local storage. Change the sidecar version when changing the
estimator. An invalid entry triggers recomputation without overwriting
it. Fixed limits ignore this file. cloth_walk_cache_hit reports actual
reuse separately from cloth_rear_cache_hit.

Release i7-13700KF, RTX 4070 Ti, same Bedroom DXR 1080p 384 spp auto
settings. Alternate 69b21a7 and new executable with warm parent and
warm limits. Scene load ms by seed:

| seed | recompute limits | read limits |
|---|---:|---:|
|42|843.95|844.33|
|142|849.87|831.14|
|242|835.33|838.97|
|342|845.97|832.09|

Mean 843.78 → 836.63 ms. Two pairs slower, no robust speed claim.
The 9-byte payload excludes filesystem overhead. Reuse skips both
connectivity passes but still validates geometry and rebuilds the map.
All four PFMs and batch bounce/shadow counts matched, as did the seed
42 final PNG both before and after reuse. CPU/DXR test_cloth_cache.py
checks existing and fresh parents, corruption, fixed override, 256 and
multiple materials. No new Vulkan or Mitsuba test or new Issue proposal.

### Material-specific lateral cloth diffusion

After `surface-detail sheet felt-walk`, specify `cloth-sigma-um sheet 4000`
to set the per-axis standard deviation of the in-plane Gaussian to 4 mm.
CPU and DXR support integer 1..32767 micrometres, default 2000, also
for felt-diffusion and felt-shell. This parameter is an artistic model
input, not a measured property of the bedding. It changes neither the
32% branch probability nor the rear free path. Displacements that reach
an open boundary or exceed the walk budget still revert to the original
hit, so observed spread can saturate on narrow or finely tessellated
sheets. DXR uses the high 15 bits of the finish/budget word. No larger
GPU material buffer is needed.

Automatic budgets target 3.2 times each material's sigma. The 0.08 mm
strip test chooses 80, 160 and 256 for 1, 2 and 4 mm, matching explicit
budgets. Geometry caches remain reusable. Non-default limits are keyed
by the ordered material profile and checked against exact sigma bytes.
test_cloth_cache.py switches from 256 to 64 crossings and back.

test_felt.py, single quad felt-diffusion, 64×16, seed 42, 512 spp,
depth 2. Mean linear RGB on shadow side columns [35,38):

| sigma | CPU | DXR |
|---|---:|---:|
|0.5 mm|0.000884|0.000795|
|2 mm|0.019295|0.019955|
|4 mm|0.029002|0.029594|

Bedroom DXR Release RTX 4070 Ti, same 1920×1080 384 spp settings,
seed 42, --felt walk --cloth-walk-edges auto --cloth-sigma-um N.
All selected 48. Compare with 2000, whose PFM and PNG matched the
previous default exactly. One run each, no timing inference.

| N | linear RGB RMSE | final 8-bit RGB MAE | peak absolute difference | dispatch ms |
|---|---:|---:|---:|---:|
|500|0.008330|0.08184|7|1810.2|
|2000|0|0|0|1929.4|
|4000|0.008875|0.08529|8|2349.2|

Differences include sampling noise and postprocessing. No new Mitsuba
or Vulkan comparison. No updated Issue proposals at experiment start.

### UV-oriented in-plane diffusion

After surface-detail, use `cloth-sigma-um sheet 4000 500` for a 4 mm
standard deviation along texture U and 0.5 mm perpendicular to it on
the geometric surface. Supply one width or two equal widths to keep
the original isotropic sampling, including the old random directions.
The anisotropic draw scales the two components of the same Gaussian
sample, with no new random numbers or intersection calls in the sampler.
The subsequent path may change. DXR stores the optional second width
in the high bits of the fabric GGX flag word and masks it before shading.
Auto crossing budgets and cached limits use the larger sigma. These
are artist parameters. A sheared chart uses an orthogonal second axis,
not the raw V derivative. Orient once on the exit face and unfold through
hinges as before. This assumes locally continuous yarn orientation.
Degenerate UVs retain the existing isotropic local shading fallback.

test_felt.py, 64×16, seed 42, 512 spp, depth 2. Keep the two triangles
and blocker fixed, rotate UVs only. Mean linear RGB on the shadow side
at columns [35,38). --preview probe.png also writes probe-axes.png,
showing the following four rows at identical exposure.

| UV turn | U / perpendicular mm | CPU | DXR |
|---|---|---:|---:|
|0°|4 / 0.5|0.029199|0.029800|
|0°|0.5 / 4|0.000877|0.000790|
|90°|4 / 0.5|0.000884|0.000932|
|90°|0.5 / 4|0.028867|0.029377|

Bedroom DXR RTX 4070 Ti Release, 1920×1080, 384 spp, seed 42, same auto
settings as above. --cloth-sigma-um 4000 --cloth-cross-sigma-um 500
versus 2000/2000 gave linear RGB RMSE 0.008970 and 8-bit final RGB MAE
0.0901 (peak 8). Swapping the widths gave 0.008953 and 0.0908 (peak 9).
All three selected 48 edges and reused cached limits. The equal-width
PFM and PNG matched the previous default byte for byte. Differences
include noise. No speed claim, measured anisotropic fit, new Mitsuba or
Vulkan comparison. No updated Issue proposal at experiment start.

### Follow both yarn directions on a sheared chart

Use `cloth-axes sheet uv` after surface-detail to orient each lateral
Gaussian component along its own normalized geometric UV derivative.
The default `orthogonal` preserves the previous perpendicular frame.
The two random draws and packed DXR material size stay unchanged. The
new mode takes the high bit of the fabric reduction word. The UV chart
must represent yarns, which is not guaranteed for a texture atlas.

For unit directions u,v and widths a,b the resulting covariance is
a² uuᵀ + b² vvᵀ. Its trace remains a²+b². A chart with nearly parallel
yarns can concentrate most spread along one direction. Auto mode uses
ceil(hypot(a,b)) in micrometres as an orientation-independent upper
bound on principal sigma, even if a=b. This can overbudget orthogonal
charts. It does not guarantee a sufficient number of crossings.

Use test_felt.py --preview probe.png. The last three rows of
probe-axes.png show a straight chart following V, then a sheared chart
with orthogonal and UV modes. Positions and blocker fixed, U=x-y and
V=y in normalized coordinates, 0.5/4 mm widths. Mean linear RGB in
shadow columns [35,38), 64×16, 512 spp, depth 2, seed 42:

| backend | straight UV | shear orthogonal | shear UV |
|---|---:|---:|---:|
| CPU |0.000877|0.000862|0.024399|
| DXR |0.000790|0.000820|0.024972|

Bedroom RTX 4070 Ti Release DXR 1920×1080 384 spp seed 42, previous
auto settings and --cloth-sigma-um 500 --cloth-cross-sigma-um 4000.
Compare --cloth-axes orthogonal with --cloth-axes uv. Both chose 48.
Previous orthogonal PFM and PNG unchanged. UV vs orthogonal linear
RGB RMSE 0.007558, final RGB MAE 0.07591/255 and peak 8/255. One
realization includes sampling differences. No speed or measured yarn
claim. No new Vulkan or Mitsuba comparison or updated Issue proposal.

### Bound rear distance from both faces

For opt-in cloth rear bounds (cache v4), use Euclidean box separation and
the maximum of both face-plane interval gaps. A triangle can miss the
other face even when its infinite plane intersects it. Keep the original
guard and conditioning checks. A higher incumbent can prune fewer nodes.
At 128 visits retry the old max-axis/source-plane search once, then fail
open. This trades up to another 128 visits on cache misses for better bounds.

Bedroom DXR RTX 4070 Ti Release, same UV run as above (1920×1080, 12×32 spp,
seed 42). Compare v3/v4 bounds bytes after matching geometry and adjacency.
Of 89,584 faces, 13,744 improved and none decreased (1,166 decreased without
retry). At a hypothetical 3 mm limit, faces with bound ≤3 mm fell from
43,349 to 39,978 (−7.78%). This uniformly counts faces, not actual ray
traffic or GPU time. Transport PFM and final PNG matched byte for byte.
CPU geometry tests cover diagonal boxes, reverse projection and crossing
quads. No new Mitsuba comparison. GraphicsLab and provable-skips unchanged.

### Account for the direction of the rear ray

Cache v5 adds an axis travel bound to the opt-in CPU/DXR prepass. For box
gap g and source unit normal n on each axis, a ray along −n must travel
at least g/abs(n) in exact arithmetic (a stationary axis cannot cross a
positive gap). Use max(0,g−guard)/(abs(n)+0.002) and keep the final guard.
The FP32 margins are empirical, especially for nearly degenerate input.
This argument does not apply to randomized transmission directions.
No new shader instructions. Extra divisions per source and multiplies per
visited box on cold preparation were not timed separately.

RTX 4070 Ti, Release DXR, 1920×1080 Bedroom UV run above. Compare warm
cache pairs in AB/BA/AB/BA order at seeds 42, 142, 242, 342. For each
pair, hold executable and scene fixed, copying the previous bounds payload
and its checksum under the new version header in an isolated cache after
checking identical geometry and adjacency. Both sides reported cache hits.
To repeat with separate builds, warm each version with its own cache and run
the same variant with 32 samples, seed, depth 8 and these flags

    --batch-passes 12 --compact-mesh --rr-depth 3 --quarter-indirect --coherent-pairs --gpu-sum

| Pair | Mean batch bounce rays before → after | Mean GPU dispatch ms before → after |
| --- | --- | --- |
| v3 → v4 | 734,428,057 → 733,913,256 | 2272.85 → 2328.80 |
| v4 → v5 | 733,913,256 → 733,239,690 | 2181.91 → 2186.95 |

Every paired PFM matched byte for byte and shadow counts were unchanged.
The two series ran separately. The v5 paired time differences ranged
from −25.20 to +24.66 ms. No GPU speedup established. The aggregate
counter includes ordinary bounces, so its 0.162% cumulative reduction
cannot be read as a percentage of rear rays alone. No Mitsuba rerun.

### Reject rear candidates by direction and projected outline

The normal ray moves away from a box already on the wrong side of a
signed axis. For opposed normals it also moves deeper behind the source
plane and toward the positive side of the target plane. Reject when either
polygon is wholly on the positive side of the other plane beyond the guard.
Finally project onto axes perpendicular to the source edges and normal.
A gap exceeding the position guard plus 0.004 × 30 mm of lateral drift
rules out a hit. Source axes alone are sufficient for rejection, incomplete
for overlap testing. Quads have no diagonal edge. As in v5, the float
margins are empirical. Use only for fixed normal probes.

Same Bedroom RTX 4070 Ti warm-cache protocol and four seeds as above,
each series paired against v5. Experimental v6 (direction only) saved
9,949.75 batch bounces on average. Cache v7 (both tests) saved 20,444.5
of 733,239,689.75 (0.00279%). All eight PFM pairs were byte identical.
Shadow counts matched. The v7 dispatch differences were −341.43, +2.30,
−18.07 and +16.45 ms. The first pair dominates the mean, so there is
no reliable speed claim. The optional prepass remains off by default.

Core i7-13700KF, MSVC x64 /O2, in one process with the scene already loaded, alternating
v5 and v7 boundClothRear after one warmup each, ten calls per version.
Mean CPU time was 75.28 → 76.42 ms, median 75.04 → 75.46 ms, excluding
cache I/O. CPU and DXR felt/cache tests plus obj_loader cover the change.
No new Mitsuba measurement.

### Indexed geometry and object metadata costs

DXR --trace-mesh (Bedroom --dxr-mesh trace) keeps the compact-mesh
triangle packing and conditional vertex indexing, changing only the
triangle BLAS hint from minimize-memory to prefer-fast-trace. Same v7
Bedroom UV batch, RTX 4070 Ti Release, 1920×1080, 12×32 spp, seeds
42/142/242/342, alternating order against --dxr-mesh indexed.
The triangle allocation grew from 83,677,568 to 108,259,584 bytes.
Dispatch grew from 2214.27 to 2266.38 ms (all four slower), mean
linear RGB RMSE 0.001686. Different traversal can change hit selection.
Keep indexed for these comparisons. The hint is for experiments.

Separately, pass --object-runs to rt_dxr or bedroom_effects.py to replace
primitive_objects in JSON with primitive_object_runs, ordered [count,name]
pairs including empty names. Counts are positive and sum to primitive_count.
The ID matte tool accepts both layouts and looks up runs by exclusive end.
Use the default array when other readers require it or names change often.

Same paired protocol with indexed mesh fixed. All PFM bytes and decoded
names matched. Mean JSON size fell from 6,194,941 to 4,667 bytes. Python
read_text plus json.loads took 42.07 vs 0.91 ms without expansion.
Process launch through exit averaged 4433 vs 4307 ms (four paired savings
81–232 ms), GPU dispatch 2221 vs 2216 ms. This targets host I/O and parsing.
The full Bedroom wrapper also reproduced the prior final PNG. No new
Mitsuba run. GraphicsLab and provable-skips unchanged.

### Scatter around sharper textile folds

After surface-detail sheet felt-walk, set cloth-fold-degrees sheet 65
or use --felt walk --cloth-fold-degrees 65 in bedroom_effects.py.
Integer 1–90 limits the change of adjacent geometric normals per edge.
Omission retains the strict dot > 0.8 connectivity test. Only consistently
wound manifold edges of the same material and object qualify. The CPU
builds adjacency for both backends. DXR still guards the rotation against
unstable reconstructed normals. Changing the cutoff invalidates the
connectivity and automatic budget cache, even with identical vertices.
No extra ray query per crossing. A larger cutoff can increase walk work
and leak energy across a modeled crease that should be a seam.

Release CPU and RTX 4070 Ti DXR, test_felt.py 60° fold, 64×16, 512 spp,
seed 42. Mean linear RGB in columns 33–35 with default and 50° was
0.000327 CPU and 0.000354 DXR. At 65° it reached 0.023989 and 0.024034.
The two restrictive images matched exactly per backend. obj_loader also
checks a 90° round trip. Both cloth cache suites passed.

Bedroom DXR 1920×1080, 12×32 spp, seed 42, UV axes 500/4000 µm,
automatic walk, indexed mesh, GPU sum, object runs, same settings as above.
Default PNG matched the prior run. At 65°, 1,690 linear pixels changed,
RMSE 0.000289. After denoising and display processing, 8,355 pixels
changed, 8-bit channel MAE 0.00143, maximum 4. This is an artistic
connectivity control, not a measured crease model. No new Mitsuba run.

### Limit normal deviation over a complete cloth walk

Optional scene line cloth-turn-degrees sheet 50 after surface-detail
sheet felt-walk, or --cloth-turn-degrees 50 in bedroom_effects.py.
Integer 1–179. Unlike cloth-fold-degrees, this compares every visited
geometric normal to the entry normal, rolling back the displacement if
any dot product falls below cos(limit) − 1e−6. This limits maximum
deviation, not integrated curvature. It can reject an intermediate face
even if the final normal returns to the initial direction. The adjacency
and automatic edge budget are unchanged. DXR stores the angle in bits
8–15 of the fabric reduction word. No new buffers or intersection queries.
One threshold per walk and an extra dot test per crossing when enabled.
The cutoff is a control for light leakage, not a physical absorption law.
Subdividing a bend still changes geometry and sampling near its hinges.

Release CPU and RTX 4070 Ti DXR, test_felt.py, 64×16, 512 spp, seed 42.
Two 30° hinges 0.3 mm apart pass a 50° per-edge cutoff. With a 50°
entry-relative limit, mean linear RGB in shadow columns 33–35 fell
from 0.024419 to 0.000194 CPU and 0.024898 to 0.000136 DXR. At 65°
the unrestricted results were reproduced exactly. obj_loader checks
the inclusive 60° endpoint. Both cache suites passed.

Bedroom DXR 1920×1080, 12×32 spp, seed 42, UV axes, indexed, GPU sum,
automatic edge budget, object runs, same settings as above. At 500/4000 µm
and default adjacency the 50° turn limit changed no linear pixels.
At 4000/12000 µm with the per-edge cutoff fixed at 50°, adding the 50°
turn limit changed 1,513 linear pixels (RMSE 0.0003163). Final PNG changed
8,172 pixels, channel MAE 0.00139, maximum 4/255. Dispatch was 2041 vs
1998 ms, one pair only, with 575 more bounces and 1,031 more shadow rays.
No speed claim or new Mitsuba comparison. GraphicsLab and provable-skips
unchanged.

### Carry the shading frame around cloth hinges

Optional cloth-frame sheet follow after surface-detail sheet felt-walk
or --cloth-frame follow in bedroom_effects.py. Default fixed keeps the
original shading orientation. The walk already rotates the remaining
displacement. Follow also rotates one tangent at each hinge. On successful
arrival, orthogonalize it against the last normal and use the two frames
to rotate the shading normal, incident direction and both yarn vectors.
This preserves their relative angles even across multiple hinges. A
rejected walk leaves the frame unchanged. No extra random draw, ray
query or adjacency data is required for the rotation. Subsequent lighting
and paths can change. This models directional memory, not measured
multiple scattering. It does not resample textures on the destination.

Release CPU and RTX 4070 Ti DXR. In the preceding two-hinge 512 spp
test without a turn limit, mean linear shadow RGB rose from 0.024419 to
0.026897 CPU and 0.024898 to 0.027448 DXR. obj_loader checks frame
rollback, orientation and round-trip direction. Both felt and cache
suites passed. Invalid modes and non-walk materials were rejected.

Bedroom DXR 1920×1080 12×32 spp, 65° per edge, 4000/12000 µm UV spread,
indexed mesh, automatic walk, GPU sum, object runs. Fixed reproduced
the previous PNG for seed 42. Follow changed 556,266 displayed pixels,
channel MAE 0.132 and maximum 10 on a 0–255 scale. Four warm pairs
(seeds 42,142,242,342 in AB/BA/AB/BA order) had average linear RMSE
0.01206, mean relative RGB change +0.0139%, 66,878 extra batch bounces
and 140,273 extra shadow rays. Dispatch increased 1950.88 → 1972.54 ms
(+1.11%, slower in all four pairs). Keep optional. No new Mitsuba run.
GraphicsLab and provable-skips unchanged.

### Sample dye at both endpoints of a cloth walk

Set cloth-albedo sheet paired after surface-detail sheet felt-walk, or
--cloth-albedo paired in bedroom_effects.py. Default local keeps the
camera-side sample. With a deterministic material albedo map, recompute
UV and LOD on the destination primitive after lateral or rear movement.
Use the geometric mean of the two linear RGB texture samples, channel by
channel, retaining the local relief factor. This symmetric approximation
preserves uniform dye and blocks a channel when either end is black.
It does not integrate a measured absorption profile along the path.
Only moved points require the second lookup. Stochastic albedo and sheets
without a material map use local behavior. Collapsed UVs can trigger the
existing isotropic fallback. DXR clamps the denominator at 1e-30.

CPU and DXR Release test_felt.py, 64×16, seed 42, 512 spp. Across a UV
seam with dyes (1,.25,0) and (.25,1,1), shadow columns 33–35 matched a
uniform (.5,.5,0) reference within 0.0001 per channel mean. Felt tint
is nonlinear. Paired/local red was 2.0282 CPU and 2.0278 DXR, not exactly
2. Both felt suites, invalid mode checks and obj_loader passed.

RTX 4070 Ti Bedroom, preceding follow settings (65°, UV 4/12 mm),
1920×1080, 12×32 spp, warm alternating pairs 42/142/242/342.
Local reproduced the previous PNG at seed 42. Paired changed 47,820
displayed pixels with channel MAE 0.0103 and maximum 4/255. Mean linear
RMSE 0.001617. Mean dispatch increased from 2436.81 to 2488.28 ms
(+2.11%, three slower pairs). Mean bounces and shadows fell by 3676.5
and 3044 due to changed path weights, not a traversal optimization.
No new Mitsuba comparison. GraphicsLab and provable-skips unchanged.

### Preserve cloth transport on collapsed UV charts

Before this fix the isotropic surface fallback overwrote the detail code
used to enable diffusion, shell and mesh walks. Use the requested mode for
transport while retaining isotropic surface shading on invalid charts.
For independent yarn displacements of widths a,b along unit vectors,
E[distance²] = a²+b² even for oblique axes. Use sqrt((a²+b²)/2) on each
geometric tangent axis when no yarn frame exists. This preserves the
unclipped second moment, not directional structure or boundary acceptance.
It also changes RNG consumption on affected paths. No new scene setting.

Release CPU and DXR test_felt.py, 64×16, 512 spp, seed 42. Constant UVs
on two adjoining triangles previously produced zero in the shadow test.
With local dye, columns 33–35 now average 0.027611 CPU and 0.027300 DXR.
Paired dye gives 0.012276 and 0.012142. On each backend the 1400/3400 µm
fallback matched a 2600 µm isotropic render exactly. Collinear UVs with
reversed widths also matched. Single-face diffusion, shell, walk and
obj_loader checks passed.

Bedroom DXR Release RTX 4070 Ti, 1920×1080 12×32 spp, seed 42, same
follow + paired settings as above, 65° folds, UV axes 4/12 mm. Of 89,584
bedsheet triangles, 1,112 in loft-Mesh041.obj had absolute UV determinant
at most 1e-12 using the OBJ text in double precision. This is not a count
of FP32 shader invocations. Compared to 3b7725a, linear RMSE 0.004372,
231,566 displayed pixels changed, channel MAE 0.0472 and peak 15/255.
The restored work added 59,820 batch bounces and 8,947 shadows. Runs
overlapped other tests, so no timing claim. No new Mitsuba comparison.
GraphicsLab and provable-skips unchanged.
