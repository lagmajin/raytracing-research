# NRD と既存の動的鏡面実験

## 版と調査範囲

2026-12-24時点で NRD v4.18.0、commit `8f12a22fc90e6a3c7f5da4c9c3103633c842963a` を確認した。付属の NVIDIA RTX SDK License はSDKの再配布、変更、派生物を制限するため、ソースとビルド成果物をこのリポジトリへコピーしない。公式の[README](https://github.com/NVIDIA-RTX/NRD/tree/v4.18.0)は D3D12 / Vulkan / D3D11 と NRI 経由または低レベルRHIの統合を説明する。

NRD CMake が固定する直接依存の MathLib v11、NRI v191、ShaderMake commit `3f01623a76b092ac127d2debd79a672f55d77665` のLICENSEも確認し、いずれも permissive なMIT許諾だった。今回の変更はビルド用スクリプトと調査文書だけで、これらのコード・バイナリは追跡していない。将来バイナリを配布する場合は、NRIが取得する推移依存も含め個別に再確認する。

`tools/build_nrd.ps1` はタグとcommitを検証して取得し、`NRD_STATIC_LIBRARY=ON`, `NRD_NRI=ON`, DXIL 埋め込みでCMake構成・Releaseビルドを行う。NRD、NRI、ShaderMake、依存物を取得し、DXIL / SPIR-V / DXBC の各159タスクが成功、`NRD.lib` (15,238,456 bytes) が生成された。これはコンパイル確認であり、アプリ統合、dispatch、画質、GPU時間の実測ではない。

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

`--probe 5|6` はガイド検査専用で、各画素のパス放射輝度を出さない。probe 6 の距離も完全鏡面の一次面に限るため、NRD向けの diffuse/specular radiance 分離、任意ローブの hit distance、motion vectors は未実装。次は同一標本から radiance と AOV を同時に出し、行列規約・カメラ移動の再投影を検査する。

NRD の公式ガイドでは、Diffuse / specular の分離、normal・roughness、viewZ、motion vectors とローブに合う hit distance が必要で、hit distance は通常一次交差後の最初の当たりを基準にできる。2D motion は奥行き方向の移動情報を欠くため、まずカメラ行列からの内部再投影か2.5D motionを使う。入力放射輝度は正である必要があり、RELAX は二次モーメントの範囲にも注意する。詳細は[公式の noisy inputs と motion 説明](https://github.com/NVIDIA-RTX/NRD/blob/v4.18.0/README.md)を参照。

同版の `Denoiser::REFERENCE` は `IN_SIGNAL` だけを受けるスカラー信号の時間収束確認用で、RGBの鏡面放射輝度をデノイズする REBLUR / RELAX の代用にはならない。将来、AOV統合前の配線確認に使う場合も、#19 の画質比較とは別の検査として扱う。

## 比較の進め方

最初は同じ4 spp層化入力から AOV と NRD入力テクスチャを出し、静止・カメラ回転の短い系列で REBLUR と RELAX を動かす。現行の固定混合、mode 12、未処理4 sppを同じMitsuba参照・seedで比較する。次に遮蔽進入と視点移動を追加し、全画面MSEだけでなく鏡面領域、細線・残像、時間変動を分ける。NRD dispatchのGPU timestampと同期込み時間を取り、入力生成・前後処理・履歴のVRAMも別計上する。

この測定はまだ行っていない。現在の判断は「統合可能性あり、品質・速度は未判定」。#19 の既存結果をNRDの代替や比較済み結果とは扱わない。
