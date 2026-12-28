# NRD と既存の動的鏡面実験

## 版と調査範囲

2026-12-24時点で NRD v4.18.0、commit `8f12a22fc90e6a3c7f5da4c9c3103633c842963a` を確認した。付属の NVIDIA RTX SDK License はSDKの再配布、変更、派生物を制限するため、ソースとビルド成果物をこのリポジトリへコピーしない。公式の[README](https://github.com/NVIDIA-RTX/NRD/tree/v4.18.0)は D3D12 / Vulkan / D3D11 と NRI 経由または低レベルRHIの統合を説明する。

NRD CMake が固定する直接依存の MathLib v11、NRI v191、ShaderMake commit `3f01623a76b092ac127d2debd79a672f55d77665` のLICENSEも確認し、いずれも permissive なMIT許諾だった。今回の変更はビルド用スクリプトと調査文書だけで、これらのコード・バイナリは追跡していない。将来バイナリを配布する場合は、NRIが取得する推移依存も含め個別に再確認する。

`tools/build_nrd.ps1` はタグとcommitを検証して取得し、`NRD_STATIC_LIBRARY=ON`, `NRD_NRI=ON`, DXIL 埋め込みでCMake構成・Releaseビルドを行う。NRD、NRI、ShaderMake、依存物を取得し、DXIL / SPIR-V / DXBC の各159タスクが成功、`NRD.lib` (15,238,456 bytes) と NRI v191 の `NRI.lib` / `NRI.dll` が生成された。これはコンパイル確認であり、アプリ統合、dispatch、画質、GPU時間の実測ではない。

再現コマンド:

```powershell
pwsh -NoProfile -File tools/build_nrd.ps1
```

## 既存実験から接続できる信号

既存の [鏡面履歴実験](mirror-clamp.md) はRTX 4070 Ti、192²、4 spp、24フレームの系列とMitsuba参照を持つため、画質条件は再利用できる。ただし現在のDXRシェーダーは最終RGBを `RWStructuredBuffer<float4>` に書き、NRD用の入力テクスチャと補助信号を出していない。

| NRD の信号 | 現状 | 追加が必要なもの |
|---|---|---|
| Diffuse / specular radiance | 経路全体を合算 | 最初の材質ローブ別に標本と放射輝度を分類。材質発光は別扱い |
| Normal / roughness | 交差時に法線と材質ID、GGX alphaをシェーダー内で得るが出力しない | 初回交点からエンコードしたガイドを書き出す |
| View-space depth | レイ距離は交差時にあるが未出力 | 行列規約を揃えた viewZ を出す |
| Motion vectors | 画素単位の対応ベクトルなし | カメラ・物体の前後フレーム変換とジッターを出す |
| Lobe hit distance | 後続交差の距離を出していない | diffuse / specular に対応するローブ内距離を記録 |
| 履歴とdispatch | 各フレームの再投影フィルタはPythonから個別DXR実行 | NRI/NRDを同じD3D12 device・queueへ接続し、履歴リソースを維持 |

## 最初の DXR AOV 診断

NRD 本体の接続に先立ち、`--probe 5` は初回レイの view-facing normal と roughness、`--probe 6` は viewZ・roughness・材質種別と、鏡面一次ヒットからの反射先距離を RGBA32F に記録する。ガイドは画素中央の1レイで作り、要求 spp に依存させない。通常の PFM とは別に `<output>.aov.raw` を出力する。raw は画像順の連続 float32 RGBA、幅×高さ×16 bytes。

既存の `scenes/specular.rt`、RTX 4070 Ti で確認した例では、64×64・要求4 sppのプローブ出力が各 65,536 bytes（4096×16）だった。normal 長は交差画素で 0.9999918〜1.0000094。viewZ は 3.54277〜5.3、材質種別は 0〜3、鏡面反射先距離は最小 0.0824、未取得を示す sentinel は 1e6 だった。これはフィールド生成と形式の検査であり、参照画像との幾何一致、時間再投影、NRD入力適合、denoise品質や速度の検証ではない。

```powershell
build/rt_dxr.exe scenes/specular.rt out/nrd/specular-normal.pfm 4 42000 5 --camera-strata --no-stats --resident 1 --probe 5
build/rt_dxr.exe scenes/specular.rt out/nrd/specular-guides.pfm 4 42000 5 --camera-strata --no-stats --resident 1 --probe 6
```

`--probe 5|6` はガイド検査専用で、各画素のパス放射輝度を出さない。probe 6 の距離も完全鏡面の一次面に限る。probe 7 では同じ経路標本の radiance と初回 AOV を同時に出すようにしたが、NRD規約のローブ分離、動的 motion vectors、時間再投影はまだ未実装。

その次段階として `--probe 7` は各画素の通常の spp を追跡し、全経路寄与を一次ヒットの材質種別で diffuse / specular に排他的分類する。通常 PFM に加えて `.aov.raw` に4枚の float4 面を並べる（1画素あたり64 bytes）:

| 面 | RGBA |
|---|---|
| 0 | diffuse RGB と、diffuseに分類された最初の標本のBSDF継続交点距離 |
| 1 | specular RGB と、specularに分類された最初の標本のBSDF継続交点距離 |
| 2 | 最初に一次面へ交差した標本の view-facing normal と roughness |
| 3 | 同じ標本の viewZ、未実装の motion 2成分（0）、一次材質種別（未交差は `-1`） |

RTX 4070 Ti、`specular.rt` の64²・4 spp・seed 42000 ではrawが262,144 bytesだった。diffuse+specularの再合成と通常RGBの最大差は `2.98e-8`、平均絶対差は `7.55e-11`。放射輝度が非ゼロの画素数は各側3334 / 714、交差部のnormal長は0.9999927〜1.0000089、roughnessは0〜1。各hit distanceは対応する一次材質クラスの最初の標本から取得し、クラスに標本がなければ1e6とする。比較した経路寄与は全て一度だけ分類され、合算で通常画像を再構成する。

同条件で9回の常駐dispatchを比べると、通常描画のGPU時間中央値 / p95 は 0.096256 / 0.096870 ms、probe 7 は 0.097280 / 0.098304 ms（中央値+1.06%、p95+1.48%）。probe 7と通常画像は同一seedでbit一致した。これは64²の単一シーンでのシェーダー追加費用で、タイマーの量子化もあり、一般的な速度比ではない。読戻し待ちやファイル保存を含まないdispatch時間である。

この分割は一次材質種別に経路全体を割り当てる診断上の近似で、混合ローブ材質に対する厳密なNRD用ローブ分離ではない。ガラス一次面をspecular、一次発光面をdiffuse側に割り当てる。viewZ と motion はサンプル0のジッター付き一次レイに基づき、motion は常に0のため静止画専用。NRDのテクスチャ形式・座標空間・roughness規約にはまだ変換していない。追加出力/readback は各64 bytes/画素（64²では各256 KiB、合わせて512 KiB）であり、NRDの処理時間・画質・時間再投影の証拠にはならない。

```powershell
build/rt_dxr.exe scenes/specular.rt out/nrd/specular-nrd-input.pfm 4 42000 5 --camera-strata --no-stats --resident 9 --probe 7
```

NRD の公式ガイドでは、Diffuse / specular の分離、normal・roughness、viewZ、motion vectors とローブに合う hit distance が必要で、hit distance は通常一次交差後の最初の当たりを基準にできる。2D motion は奥行き方向の移動情報を欠くため、まずカメラ行列からの内部再投影か2.5D motionを使う。入力放射輝度は正である必要があり、RELAX は二次モーメントの範囲にも注意する。詳細は[公式の noisy inputs と motion 説明](https://github.com/NVIDIA-RTX/NRD/blob/v4.18.0/README.md)を参照。

同版の `Denoiser::REFERENCE` は `IN_SIGNAL` だけを受けるスカラー信号の時間収束確認用で、RGBの鏡面放射輝度をデノイズする REBLUR / RELAX の代用にはならない。将来、AOV統合前の配線確認に使う場合も、#19 の画質比較とは別の検査として扱う。

## 同一 D3D12 device / queue での RELAX 配線プローブ

`tools/nrd_probe.cpp` はNRD v4.18.0の統合層を使い、アプリ側で作ったD3D12 device / direct queueとcommand listをNRI wrapperへ渡す任意実行体である。合成64×64入力に加え、`rt_dxr --probe 7` のAOV rawを受け付ける。後者ではビルド時に外部SDKの `Shaders/NRD.hlsli` をincludeして、diffuse/specular radianceとsecondary hit distance、normal/roughnessをNRD frontend形式へpackしてからRELAXへ渡す。SDKコードはリポジトリへ複製しない。CMakeターゲットは初期状態で無効で、外部SDKとDXCを指定した場合だけ作られる。

```powershell
cmake -S . -B build-agility `
  -DRT_AGILITY_SDK_DIR="$PWD/build-agility/deps/sdk" `
  -DRT_ENABLE_NRD_PROBE=ON `
  -DRT_NRD_ROOT="$PWD/out/nrd-v4.18.0" `
  -DRT_NRI_ROOT="$PWD/out/nrd-build/_deps/nri-src" `
  -DRT_NRD_LIBRARY="$PWD/out/nrd-v4.18.0/_Bin/Release/NRD.lib" `
  -DRT_NRI_LIBRARY="$PWD/out/nrd-v4.18.0/_Bin/Release/NRI.lib" `
  -DRT_NRI_RUNTIME="$PWD/out/nrd-v4.18.0/_Bin/Release/NRI.dll" `
  -DRT_SHADERMAKE_LIBRARY="$PWD/out/nrd-build/_deps/shadermake-build/Release/ShaderMakeBlob.lib" `
  -DRT_NRD_DXC_EXECUTABLE="$PWD/build-agility/deps/dxc/build/native/bin/x64/dxc.exe"
cmake --build build-agility --target rt_nrd_probe -j 8
./build-agility/rt_nrd_probe.exe
```

RTX 4070 Tiで合成入力を実行し、`output_finite=32768 output_nonzero=12288` を確認した（2出力×64²×RGBAの全half値が有限、非ゼロは12288値）。続いて `rt_dxr --probe 7` が書く4面float32 rawを読み込み、NRD pack shaderとRELAXを同じdevice/queueで実行。こちらは `output_finite=32768 output_nonzero=18460` だった。出力テクスチャをGPUからreadbackし、値が有限で、全ゼロでないことまで確認している。

```powershell
build-agility/rt_dxr.exe scenes/specular.rt out/nrd/probe7-relax.pfm 4 42000 5 --camera-strata --no-stats --resident 9 --probe 7
build-agility/rt_nrd_probe.exe --aov out/nrd/probe7-relax.pfm.aov.raw 64
```

これは1フレームの配線・format・有限値確認であり、画質や速度の比較ではない。probe 7の材質分類は混合BRDFの厳密なローブ分離ではなく、motionは0、CommonSettingsの投影行列も比較用に整合させていない。履歴はRESTARTで捨てているため、時間収束・再投影・残像は評価していない。`output_nonzero` はdispatch結果の生存確認に限り、出力が参照へ近いことを意味しない。SDKソース・バイナリはローカル `out/` に置き、リポジトリには加えない。

実信号をtyped textureへ変換してRELAXへ渡す経路はできた。次はmotion / matricesを揃えた複数フレームで履歴を使い、Mitsuba参照を含む同条件評価へ進む。既存probe 7の診断分類を使った段階の結果は、NRDの正式なローブ分離比較とはみなさない。

## 複数フレームの予備検査と負の結果

`rt_nrd_probe --aov-sequence scene.rt width height raw0 raw1 ...` を追加し、同じNRD instanceで2枚以上を続けてdispatchできるようにした。`--restart-each-frame` を付けると各画像をRESTARTし、履歴継続との比較出力を分ける。sceneのカメラ行列を読み、同一静止カメラ系列では前後行列を一致させる。各フレーム後にreadbackしたdiffuse/specular出力のRGB和をPFMへ保存する。D3D12/NRI snapshotはフレーム単位で作り直す必要があった。NRDのD3D12 integrationがsnapshot内のunionをNRI wrapperで上書きするため、同じsnapshotを再利用すると2フレーム目の終了時に落ちた。再生成後は3フレームの継続・再開両方が完走した。

RTX 4070 Ti、`specular.rt`、64²、4 spp、seed 42000〜42002、静止カメラ、motion=0でRELAXを3フレーム実行した。別seed 99007の1024 spp画像を参照し、線形RGB相対RMSE `||x-r||₂/||r||₂` を計算した。

| seed | 未処理 | 履歴継続 | 毎回再開 |
|---:|---:|---:|---:|
| 42000 | 0.1742 | 0.5834 | 0.5834 |
| 42001 | 0.1666 | 0.5505 | 0.5101 |
| 42002 | 0.1565 | 0.3764 | 0.5762 |

この入力ではdenoise出力が未処理より悪く、履歴継続にも改善が見られない。NRDに問題があると断定できる比較ではない。一次材質種別で分けたprobe 7 radianceは正式なローブ分離ではなく、motionは0であり、独立seedの静止画なので時間方向の標本相関がない。noisy inputとmotionの品質を揃えていない段階であり、この表は不適合な入力条件での警告的な予備結果に限る。品質・速度の採否や#19の比較完了には数えない。

ガイドを乱数標本から独立させるため、probe 7に画素中央の一次レイを追加した。4 spp画像は同seedの通常出力とbit一致した。単発dispatchでは通常0.101376 ms、probe 7 0.106496 ms（+5.05%）だったが、以前の9回測定中央値は+1.06%。単発値と中央値で差があるため、この費用は現状では確定せず、解像度別の反復測定が必要。追加AOV rawは64 bytes/画素（64²では256 KiB）。

```powershell
build-agility/rt_dxr.exe scenes/specular.rt out/nrd/relax-seq-42000.pfm 4 42000 5 --camera-strata --no-stats --resident 1 --probe 7
# 同様にseed 42001、42002も作成
build-agility/rt_nrd_probe.exe --aov-sequence scenes/specular.rt 64 64 out/nrd/relax-seq-42000.pfm.aov.raw out/nrd/relax-seq-42001.pfm.aov.raw out/nrd/relax-seq-42002.pfm.aov.raw
build-agility/rt_nrd_probe.exe --aov-sequence scenes/specular.rt 64 64 --restart-each-frame out/nrd/relax-seq-42000.pfm.aov.raw out/nrd/relax-seq-42001.pfm.aov.raw out/nrd/relax-seq-42002.pfm.aov.raw
```

## 比較の進め方

最初は同じ4 spp層化入力から AOV と NRD入力テクスチャを出し、静止・カメラ回転の短い系列で REBLUR と RELAX を動かす。現行の固定混合、mode 12、未処理4 sppを同じMitsuba参照・seedで比較する。次に遮蔽進入と視点移動を追加し、全画面MSEだけでなく鏡面領域、細線・残像、時間変動を分ける。NRD dispatchのGPU timestampと同期込み時間を取り、入力生成・前後処理・履歴のVRAMも別計上する。

この測定はまだ行っていない。現在の判断は「統合可能性あり、品質・速度は未判定」。#19 の既存結果をNRDの代替や比較済み結果とは扱わない。

## GPU 常駐プレビュー

[回転・平行移動と平面鏡の実測](../experiments/renderer-performance/live_rotation.md) に、DXR と Vulkan の同一キューで RELAX を実行する手順を追加した。RT_LIVE_NRD を有効にし、--live-nrd を指定する。先のオフライン試験と入力と設定が異なる。合成 RGB の単一信号を対象とし、ローブ分離や Mitsuba との比較は未実施。
