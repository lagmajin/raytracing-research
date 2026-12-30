# 全バウンスのNILE格子と間接光の高輝度抑制

[前回のVulkan試験](whole-wave.md)から対象をDXR CLASとVulkanの三角形クエリに拡大。
[NILE](https://research.nvidia.com/labs/rtr/publication/ahmed2026nile/)の格子要素を使った限定実装。
各頂点で面光源UVとBSDFの連続2次元抽選に別のSobol座標を割り当てた。
画素・領域・256標本ごとに平行移動し、16×16のBayer格子を巡回する。
30座標を240バイトの定数に詰め、15頂点を超えると異なる移動量で再利用する。
生成時に各座標で256通りの索引が揃うことを確認。低標本での収束改善の保証はない。
カメラ、離散的な光源選択、デルタ反射、ロシアンルーレットは従来通り。

tail は一次ヒットが拡散面のときに限り、間接光を各標本で平均前に圧縮する。
線形輝度 Y > 8 を 8 + 8(Y−8)/Y に写し、RGBを同じ倍率で縮小する。
有限の正の入力で上限16に漸近する。直接光は残るので最終画素は16を超え得る。
これは真の高輝度も失う有偏なプレビュー用近似。beauty専用でAOV再合成には使わない。

[続報：2点専用版と明部保護](nile-pair.md)

## 再現条件

RTX 4070 Ti、621.47、Windows。Release の dxr_cluster_shader と rt_dxr_agility、
build-hybrid-preview-vulkan と glslangValidator (Vulkan 1.2) を使用。
material_order.py と同じ Kitchen と dxr-combo の入力を用意して、
python experiments/renderer-performance/nile_transport.py に vk、dxr を順に渡す。
DXR は --clas-nile / --clas-tail / --clas-nileguard の排他選択。
Vulkan は RT_NILE_ALL と RT_INDIRECT_TAIL の独立したコンパイル定義。

各API内で2標本と独立seed 743の通常版64標本を比較。深度指定4。
Vulkanは面光源と間接光にそれぞれ標本数を指定。DXRはカメラのsppを指定。
Vulkanの動的試験は四角形の2姿勢を評価し、DXRは球の最終姿勢を評価した。
時間は初期化・保存を除くGPU常駐描画。先頭2回を除きVulkanは16回、DXRは更新込み14回。
反復は時間測定用で画質には累積しない。seed 42、87173で実行順を逆転。
以下は2回の中央値の平均と線形RGB MSEの平均。trim は各画像集合で画素MSE上位0.1%を除外。
MiB は取得できたローカル使用量の最大値で、瞬間最大値の保証はない。
異なる積分器・形状なのでAPIをまたいだ絶対値の優劣は判断しない。

|API|scene|mode|ms|P95平均 ms|MSE|trim|MiB|
|---|---|---|---:|---:|---:|---:|---:|
|dxr|kitchen|base|16.3430|18.061|0.748422|0.410239|658.4|
|dxr|kitchen|nile|17.0043|18.010|0.747610|0.402459|658.4|
|dxr|kitchen|tail|17.2931|18.218|0.732255|0.396116|658.4|
|dxr|kitchen|nileguard|17.6361|18.784|0.730619|0.387904|658.4|
|dxr|dynamic|base|1.4400|1.860|0.031331|0.018767|90.1|
|dxr|dynamic|nile|3.4726|4.102|0.028808|0.016488|90.1|
|dxr|dynamic|tail|4.6679|5.993|0.031331|0.018767|90.1|
|dxr|dynamic|nileguard|4.0881|4.961|0.028808|0.016488|90.1|
|dxr|tiled|base|1.5695|2.314|0.029434|0.016924|90.7|
|dxr|tiled|nile|1.5229|2.102|0.027251|0.014946|90.7|
|dxr|tiled|tail|1.4482|1.896|0.029434|0.016924|90.7|
|dxr|tiled|nileguard|1.4418|1.920|0.027251|0.014946|90.7|
|dxr-repeat|dynamic|base|1.4500|2.123|0.031331|0.018767|90.1|
|dxr-repeat|dynamic|nile|1.3949|2.109|0.028808|0.016488|90.1|
|dxr-repeat|dynamic|tail|1.4259|2.020|0.031331|0.018767|90.1|
|dxr-repeat|dynamic|nileguard|1.4733|2.010|0.028808|0.016488|90.1|
|dxr-repeat|tiled|base|1.5465|2.467|0.029434|0.016924|90.7|
|dxr-repeat|tiled|nile|1.4564|2.222|0.027251|0.014946|90.7|
|dxr-repeat|tiled|tail|1.5580|2.395|0.029434|0.016924|90.7|
|dxr-repeat|tiled|nileguard|1.6399|2.329|0.027251|0.014946|90.7|
|vk|kitchen|base|14.4353|30.116|0.358504|0.119196|1142.4|
|vk|kitchen|nile|14.5530|33.615|0.254914|0.119575|1142.4|
|vk|kitchen|tail|14.8169|18.625|0.163860|0.117763|1142.4|
|vk|kitchen|nileguard|13.3095|17.377|0.163659|0.118115|1136.7|
|vk|dynamic|base|0.3550|0.359|0.011131|0.008940|117.7|
|vk|dynamic|nile|0.3633|0.366|0.011284|0.009032|117.7|
|vk|dynamic|tail|0.3553|0.357|0.011131|0.008940|117.7|
|vk|dynamic|nileguard|0.3634|0.365|0.011284|0.009032|117.7|
|vk|tiled|base|0.3748|0.378|0.010001|0.007876|125.3|
|vk|tiled|nile|0.3838|0.387|0.010128|0.007973|125.3|
|vk|tiled|tail|0.3764|0.379|0.010001|0.007876|125.3|
|vk|tiled|nileguard|0.3847|0.387|0.010128|0.007973|125.3|

## 判定

[測定値と選択結果](measurements/nile-transport.json)。上記2回の後に dxr --repeat、report、selected を実行。
Kitchen 1920×1080、動的2種512×512。DXR dynamic 初回の一部は5〜8 ms台で異常に遅く、
原因は未確定。両動的シーンを再測定して初回も残した。再試行は同じseedで、独立な画質標本ではない。

- DXR tiled はNILE単独を実験プリセットに採用。2 seed × 2巡とも中央値・MSE・trimが低く、P95悪化は5%以内。
  選択後の再実行1.508 ms、seed 42のNILE画像と完全一致。これは事後選定で、一般の既定値は変更しない。
- DXR dynamic は再測定で改善したが初回は不安定。Kitchen はNILEのMSEの優劣がseedで反転し時間も増加。
- Vulkan Kitchen の併用は中央値とMSEが改善したが、seed 87173のP95が18.35から20.94 msに悪化。
  線形平均輝度の参照との差は2 seedとも負。プレビュー用に限定。動的2種はNILEでMSE悪化。
- Kitchenで通常版にtailだけを加えるとVulkanでは4093、4171画素、DXRでは7678、7640画素が暗くなった。
  最高輝度画素が変化したのはVulkanだけ。直接光等に残るピークの経路内訳は未検証。
  動的2種でtail単独の誤差改善はなかった。64標本参照自体にも外れ値が残り得る。
- 本体とsub1の更新Issueを確認。sub1先端654c8c0は今回の抽選の直接の移植元ではない。
  中間の更新全体は未検討のため参照済み位置は維持した。
