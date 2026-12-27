# NRI バックエンド導入計画

## 目的と現状

NRI を使う GPU バックエンドを追加し、現在の CPU と D3D12 DXR の描画経路を維持したまま、Vulkan を含む別 API でも同じレンダラー機能を段階的に動かせるか確認する。導入候補は NVIDIA の [NRI v192](https://github.com/NVIDIA-RTX/NRI/releases/tag/v192) に固定する。`main` の追随や暗黙のバージョン更新は行わない。

現在の DXR 実装は `src/dxr.cpp` と HLSL に D3D12 の device/resource/descriptor heap/command list/state object、root signature、DXR shader table と fence の扱いがまとまっており、単純な API 呼び出し置換では分離できない。NRI を既存 DXR の内部に差し込まず、独立した opt-in バックエンドとして追加する。CPU は共通の参照経路、DXR は既存の GPU 経路として残し、NRI 導入を理由に既定バックエンドや既存出力を変えない。

## 導入段階

1. **デバイスと機能の probe** — 明示的な opt-in でのみ起動する小さな実行ファイルを追加し、NRI v192 で D3D12 または Vulkan の device を作成する。adapter 名/API、必須機能、作成失敗理由を表示する。RT 機能が無い環境では明示的に skip/fail を返し、通常の CPU/DXR ビルドや起動に NRI を要求しない。この段階では scene upload や描画を含めない。
2. **compute と readback** — 小さな決定的データを compute shader で変換し、GPU から CPU に戻して期待値と比較する。upload、descriptor、dispatch、resource lifetime、barrier、queue/fence の順序をここで確かめる。レイトレース機能の検査とは分けて報告する。
3. **三角形の構築とレイ交差** — 三角形 BLAS/TLAS を作成し、単純な ray query または ray tracing pipeline の最小サンプルを動かす。ヒット/ミスと基本的な出力を readback で検証する。公式の [NRISamples `RayTracingTriangle`](https://github.com/NVIDIA-RTX/NRISamples/blob/main/Source/RayTracingTriangle.cpp) を API 利用の参照元にする。
4. **path trace への拡張** — 最小の camera ray と first-hit から始め、material、texture、複数 bounce、light sampling、AOV の順に移す。各段階で CPU と既存 DXR の既存機能・データ形式との対応、画像差、未対応ケースを記録する。 parity が確認できるまでは NRI を既定にしない。

## 移植の境界

NRI は低レベル API の共通インターフェースであり、機能差を消すものではない。ray tracing pipeline、ray query、AS build/update、descriptor indexing、shader model/format などは backend と device の能力を問い合わせ、必要な機能がなければその段階を skip または明示的に拒否する。D3D12 の state object/hit group と Vulkan の shader group/pipeline 構成は同じ概念名に単純置換できず、shader entry、binding、payload/attribute、SBT 相当のレイアウトは NRI v192 の契約に合わせる。HLSL の共通部分を再利用できる範囲と、API 固有 shader/compile 定義が要る範囲を実装時に分けて記録する。

AS についても vertex/index format、geometry flags、instance mask、scratch/build input の alignment、update/compaction の可用性とコストが異なり得る。既存 DXR の仮定を NRI 共通契約として扱わず、feature query と最小ケースで条件を確かめる。同期は NRI が自動で隠す前提にしない。resource state/layout、access/stage、queue ownership、AS build 後の shader 読み出し、readback 前の転送を各 backend の要件に沿って明示し、validation を有効にして確認する。

## 環境と前提

NRISamples の公式 README は CMake 3.30 以降と C/C++ compiler を要求し、Windows では Windows SDK と Vulkan SDK を前提にしている（[NRISamples README](https://github.com/NVIDIA-RTX/NRISamples/blob/main/README.md)）。Vulkan の ray tracing を試すには Vulkan SDK/compiler だけでなく、対応する loader、GPU、driver、および device が公開する ray tracing / acceleration structure 機能が必要。SDK がインストール済みであることだけでは GPU RT 対応を意味しない。

Vulkan SDK と shader compiler があることだけでは、GPU 上の ray tracing が使えるとは限らない。runtime adapter が `VK_KHR_acceleration_structure`、`VK_KHR_ray_tracing_pipeline` または `VK_KHR_ray_query` と必要な feature を公開するか、NRI device 作成後に確認する。ドライバや device ごとの差は capability report に分けて残す。この計画は未実装・未測定である。

## 受け入れ基準

- NRI を無効にした従来の構成で CPU と DXR のビルド・実行経路が残る。
- opt-in probe が API/device/RT capability を報告し、未対応時の挙動を明確にする。
- compute/readback と ray triangle の結果を決定的なチェックで検証する。
- Vulkan と D3D12 の compile/device/runtime 結果を別々に記録する。
- 画像品質・機能 parity と性能は実測するまで主張しない。NRI 採用そのものを高速化の根拠にしない。

## 参照資料

- [NRI v192 release](https://github.com/NVIDIA-RTX/NRI/releases/tag/v192)
- [NRI README](https://github.com/NVIDIA-RTX/NRI/blob/main/README.md)
- [NRISamples README](https://github.com/NVIDIA-RTX/NRISamples/blob/main/README.md)
- [NRISamples RayTracingTriangle](https://github.com/NVIDIA-RTX/NRISamples/blob/main/Source/RayTracingTriangle.cpp)
