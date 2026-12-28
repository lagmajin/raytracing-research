# Vulkan 室内Beautyの特殊化とGPU統計

Windows Release、RTX 4070 Ti、ドライバー621.47。比較元は [roomdense](secondary-room.md)。--ray-only --packed-vertices --triangle-positions vertex-buffer で cuts/roomauto.spv を選ぶと、標準の単一間接バウンスではSpecId 93でAOVとデノイズ等の上位ビット、94で面光源の標本数を固定する。下位の光輸送フラグと一次レイの分岐は動的に保つ。全フラグ固定の初期案はBathroom 4 sppでHDRが変化したため見送った。適応処理、対話モード、深い経路では追加の固定を行わない。比較時だけ --probe-deep-beauty で深い経路も試す。従来の roomdense は変更せず選択できる。

## 交互測定

同一コマンドでABとBAの順を入れ替え20組、先頭2組を除く。時間は各中央値、短縮率は各組の比から計算した中央値。GPUタイムスタンプはAS構築後から最終転送前まで。3840×2160を2×2平均してフルHD。4 sppは深度3、12フレーム平均、32 sppは深度6、8回累積した合計。誤差は縮小前の線形RGB。別プロセスで従来の出力ハッシュも照合した。[計測データ](measurements/auto-room.json)

|部屋・spp|従来 ms|特殊化 ms|短縮率|速かった組|最大絶対差|MSE|
|---|---:|---:|---:|---:|---:|---:|
|Bathroom 4|5.859|4.541|22.21%|18/18|0|0|
|Kitchen 4|8.545|7.939|7.13%|18/18|7.63e-6|1.14e-17|
|Bathroom 32 強制|145.341|158.683|−9.56%|1/18|3.05e-5|4.02e-15|
|Kitchen 32 強制|199.938|209.589|−4.47%|1/18|6.10e-5|3.07e-16|

最終版の単独再試験では32 spp両室が従来のHDRハッシュに復帰。4 sppは上の特殊化出力と一致した。Kitchenでビット一致が必要なら roomdense を使用する。単独の再試験（6フレーム平均、4バッチ目）はBathroom 5.51 ms、Kitchen 8.64 ms。200 FPSの持続は確認できない。

## 命令・レジスタ

--executable-stats は VK_KHR_pipeline_executable_properties を要求し、実行統計と内部表現のキャプチャを有効にする。未対応環境はこの診断を使わない。時間計測とは別のプロセスで4 spp設定を測定。Vulkanの統計では両室でサブグループ32、レジスタ96→80、スタック0。バイナリサイズはBathroom 283392→155520、Kitchen 293504→159360。ドライバーが返した内部表現は0件。SASS命令列は未取得で、nvdisasm に渡すcubinも得られていない。Local Memory Size は約2の36乗に偏る不自然な数値で、スピル量の証拠には使わない。命令単位のロード・ストア削減は未確認。[生の統計](measurements/vk-room-stats.json) の roomauto は初期案、roomauto-mask が今回の限定版。

rt_projected_vk と rt_nri_vk_gbuffer_probe をビルドして python experiments/renderer-performance/auto_room.py を実行する。統計を取るときは --timing-reference とパイプラインキャッシュを外して --executable-stats を追加する。サブ研究92では費用表の読出削減に成功してもCPU時間が増加した。今回も静的な削減量と実行時間を別に評価し、最小カットによる証明探索は描画内に移植していない。
