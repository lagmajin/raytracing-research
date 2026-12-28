# 常駐した Vulkan 出力をどこで平滑化するか

Windows / RTX 4070 Ti / Vulkan 1.4 / Release。既存の [Kitchen](rapid-room.md) と [Classroom](room-trim.md) のシーンと設定を使う。通常の出力は変更しない。

## 再現

NRI Vulkan ビルドの構成時に -DRT_ROOM_OIDN=<OIDN 2.5.1 Windows SDKのルート> を追加し、SDKのbinをPATHに加える。MSVC、rt_projected_vk と rt_nri_vk_gbuffer_probe をビルド。box と quick だけならSDKは不要。

- python experiments/renderer-performance/room_filter.py out/filter --modes box quick cuda ref64
- python experiments/renderer-performance/classroom_vk.py <warm-room.rt> out/filter/class.png --standard --frames 64 --resolve cuda
- プローブ単体では --room-resolve build-hybrid-preview-vulkan/cuts/resolve.spv box|quick|cuda。静止画の ray-only full-ray beauty 専用。AOV、適応、タイミング比較用の別パイプライン、対話ビューとは併用しない。

box は線形平均、quick は平均と色差による空間フィルタを一回の dispatch で行う。8×8の出力に12×12の共有タイルを使い、2倍SSAAでは5×5、等倍では3×3を参照。法線や時間履歴がなく細線をぼかす可能性がある。2倍時の最終ステージングはRGBA32Fで132,710,400から33,177,600バイトへ縮小。別途デバイス上に33,177,600バイトの出力が必要。

cuda は同じ平均結果を Win32 opaque handle 経由でUUIDが一致するCUDA版OIDN RTに直接渡す。Vulkanの外部所有権移管とフェンス待機、OIDN同期実行で直列化。デバイス、フィルター、入出力バッファはプロセス内で使い回す。最終画像のみホストへ転送。CUDA出力は別バッファ。非同期の画面表示やプロセス間常駐は未実装。

## Kitchen 1920×1080、4 spp

roomrapid、間接1バウンス、2×2。各方式別プロセスで65回。先頭4回と最後の保存回を除いた60回。[生データ](measurements/room-filter.json)。VulkanはGPU timestamp、CUDAは同期フィルタ呼び出しのホスト経過時間。合計は各回の和の中央値で、提出・待機・保存・表示は除外。描画時間の揺れをフィルタによる高速化とは扱わない。

|方式|描画 ms|平均と軽量処理 ms|OIDN ms|合計 ms|P95 ms|表示RMSE|線形RMSE|
|---|---:|---:|---:|---:|---:|---:|---:|
|box|7.826|0.311|0|8.134|9.274|37.15|0.975|
|quick|7.464|0.312|0|7.777|8.928|18.06|0.408|
|cuda|7.356|0.308|13.794|21.426|22.539|12.19|0.313|

全方式5 ms以内0回。CUDA準備253.68 ms。参照は同じカメラ格子で16回累積した64 spp、乱数の一部を共有する有限標本。表示RGBは0〜255。旧3×3は表示30.99、線形0.773。タイル拡張時の中心ずれを修正して再測定した。推定精度の保証はない。

## Classroom 1920×1080

Cycles 64 sppとのStandard表示RGB RMSEは未処理38.775、quick 37.229、cuda 36.243。64 spp 5バッチの最後3回の中央値は quick 描画785.01 ms、平均込みフィルタ0.096 ms。cuda 描画797.07 ms、平均0.097 ms、フィルタ14.48 ms。準備273.59 ms。従来のCUDA CLI出力と線形PFM最大差0。単発CLIの時間と常駐時間は条件が異なる。

同じCUDA処理で256 sppまで増やすと描画3255.3 ms、RMSE 36.234。右窓付近 x=[1560,1920), y=[0,640) は56.84→56.84、机付近 x=[60,1040), y=[670,980) は35.30→35.33。代理光源・材質と参照側のノイズなどを含むため、原因の分離には個別の置換試験が必要。

sub1 cb3ac4e の rendering/96、optimization/19、proof/22 は履歴の生成・移動・破棄を含む配置費用を扱う。本試験では一組の常駐バッファしかなく枠競合や復元が発生しないため、配置最適化は保留。
