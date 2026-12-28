# Vulkan の二次レイと頂点属性の配置

[従来の roomprune](resident-room.md) と同じ光路長、乱数、材質、解像度で比較した。RTX 4070 Ti、Windows Release、静止カメラ。3840×2160 の線形 RGB を 2×2 平均してフルHDにする。4 spp は深度3で12回の GPU 時間を12で割る。32 spp は深度6で8回累積した合計。AS構築、最終転送、CPU縮小、表示は GPU 時間に含めない。wall_s は各プロセスの全試行と起動・読み戻しを含む。

## 何を省くか

- --packed-vertices は --ray-only 専用。従来のラスタ用頂点から、位置・シェーディング法線・UVの8個のFP32だけを順序を変えずに転送する。BLAS構築時のストライド、分割メッシュの先頭、シェーダーの補間元を合わせる。SPIR-VのSpecId 91で形式を検査する。CPU側は従来の頂点を一度構築してから詰めるので、その一時メモリは残る。
- --triangle-positions vertex-buffer を併用すると、既存の48バイト三角形形式で位置の二重保持を避ける。圧縮頂点との併用はSpecId 92で検査する。位置を使う一次レイの再交差や面光源では頂点側の読み出しが増える。
- roomfast と roomlocal は、散乱後の重みが全成分0のとき、履歴やイベント記録などを必要としない条件で継続レイを省く。微小値の切り捨ては行わない。最終深度で発光も直接光評価もない鏡・ガラスに当たった場合は材質一式や頂点属性を展開しない。既存の不透明最近接探索と、影レイの端点処理は維持する。
- roomlocal は三角形の隣接情報の空き1ワードに材質種別を格納する。材質変更時は再構築する。3頂点の法線が幾何法線とビット一致しUV参照もない場合に補間の入力を幾何法線に置き換える案は、Bathroom 4 spp の線形HDRハッシュが変わったため撤回した。浮動小数点の演算順序が原因かは未確定。サブ研究89の操作の同一視には状態の保存が必要という考え方を参考にした。群探索の直接移植はしていない。

## デバイス上のバッファ

|部屋|頂点 160→32 B|三角形 96→48 B|合計削減|
|---|---:|---:|---:|
|Bathroom|284,114,880 → 56,822,976|56,822,976 → 28,411,488|243.9 MiB|
|Kitchen|692,783,040 → 138,556,608|138,556,608 → 69,278,304|594.6 MiB|

常駐バッファの要求バイト数。2種類の合計は三角形あたり576→144バイトで75%減。G-bufferは別に1,024バイト。ピークVRAMや実際のキャッシュミス、DRAM転送量は測っていない。

## 実測と判定

前後2回の従来版の各中央値、roomdense の単独中央値（各11バッチ、先頭2除外）。単位は ms。データ配置が異なり同一BLAS上で比較できないため、プロセスを分けた。Kitchen 4 spp の従来側は差が大きく、近い側との比較でも約3.8%短縮だが再現幅は未確定。Kitchen 32 spp は従来の範囲内。

|部屋|spp|従来1|roomdense|従来2|
|---|---:|---:|---:|---:|
|Bathroom|4|5.867|5.549|5.899|
|Bathroom|32|137.498|132.475|137.059|
|Kitchen|4|11.784|8.444|8.773|
|Kitchen|32|206.115|200.951|198.611|

各構成で最終フレームの縮小前線形 RGB が従来版と SHA-256 一致。室内の省メモリ用には roomdense を選択可能にした。5 ms は達成していない。

同じバッファを参照するシェーダーを同一投入内で交互に測った。AB、BA の順を入れ替えて20組、先頭2組を除外。各組の短縮率の中央値。負は悪化。

|部屋|spp|roompacked → roomfast|roomdense → roomlocal|
|---|---:|---:|---:|
|Bathroom|4|−0.26%|−0.32%|
|Bathroom|32|+0.31%|−1.03%|
|Kitchen|4|−1.73%|−0.88%|
|Kitchen|32|−0.71%|+0.20%|

追加判定は既定にしない。SPIR-Vの traceWalk は roomdense から roomlocal で条件分岐73→79と増えた。実行時のレジスタスピルやメモリ待ちは未測定。サブ研究90・91が扱う生成順と費用表の読み出し削減には事前の費用境界が必要で、可視性の代用には使用していない。[頂点試験](measurements/secondary.json)・[三角形併用](measurements/secondary-dense.json)

## 再現

Vulkan の rt_projected_vk と rt_nri_vk_gbuffer_probe を Release ビルドし、room_shutter.py と同じシーンを用意する。

```powershell
python experiments/renderer-performance/check_resident_room.py
python experiments/renderer-performance/secondary_room.py vertices
python experiments/renderer-performance/secondary_room.py dense
python experiments/renderer-performance/secondary_room.py report
```

--ray-only で、roomprune.spv は従来、roompacked.spv と roomfast.spv は --packed-vertices、roomdense.spv と roomlocal.spv はさらに --triangle-positions vertex-buffer を指定する。roomtail.spv は従来の頂点形式で継続判定を試す検査用。

## 低レベル最適化の優先順位

3件の並行レビューに基づく次の試験候補。ここは新規実測ではない。

1. 固定の室内Beauty用に既存の特殊化80〜83を拡張し、AOV、履歴、NRD、面光源標本数、MIS、ミップマップを一つずつ固定する。前回の特殊化ではHDR差も出ており、未使用経路を削るたびに全画像を比較する。
2. SASS とレジスタスピルは Nsight Graphics の Shader Profiler や対応ドライバの VK_KHR_pipeline_executable_properties で確認する。SPIR-V からは確定できない。交差後のID・距離・重心座標を先に取り出し、古い材質と照会状態の生存期間を短くする。材質ロードの先行と遅延を比較し、命令待ちと占有率を実測する。
3. GPU別の調整は8×8、16×4、8×4と対応するDispatchを対にする。デバイス、ドライバ、シェーダーハッシュ、深度、シーン別に記録し、小差なら既定を維持する。
4. Wavefrontの path_wave.inc では ballot と排他的ビット数で順位を決め、64レーン全継続・32レーン単位なら共有atomicを64→2回にできる試算。現在のインラインRay Queryにはそのキューも通常のRay Payloadもない。FP16状態圧縮は既存の別経路で画質を検証する。
5. [連続遮蔽](room-shutter.md)は平面上の移動遮蔽物に限定し、符号不明区間は再分割する。32時刻の一致から時刻間の可視性は結論できない。[投影影](projected-shadow-integration.md)は判定費用を複数受光点で償却できるかが課題。四隅が別の遮蔽物で覆われても内部を保証できない。
6. [ニューラル予測](../experiments/renderer-performance/neural_probes.md)は影の確定に使わず、深い拡散反射の残差補正を検討する。抽選前に予測 C と確率 p>0 を定め、独立なベルヌーイ変数 I で C + I(L−C)/p を評価。条件付き不偏な真値推定 L が必要。鏡面や履歴棄却時は p=1。学習費込みの分散×時間と残像を別枠で比較する。

[Classroom試写](classroom-benchmark.md)
