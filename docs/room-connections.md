# 面光源への接続と間接光の終端で省ける探索

## 条件と実装

[前回の一次レイ](room-beams.md)は従来の全追跡に固定し、影と間接光だけを変更した。DXRとVulkanの室内プレビューで明示的に指定する実験。静止した不透明三角形、1〜16個の有限面光源、黒い環境、リンク・参加媒質・Unlitなし。被写界深度や時間蓄積は使わない。光源、形状、遮蔽規則を変えたら表を再構築する。

### 受光面と光源の全組合せを画素ごとに試さずに済むか

AS入力と同じFP32座標で、対角線を共有する2三角形が軸平行な矩形を覆うことを確認する。各光源につき面積と距離で最大12候補を選ぶ。候補に入れなかった遮蔽物は省略の機会を減らすだけで、可視とは判定しない。

矩形平面の両側に光源と受光面の境界箱があるとする。光源から平面までの距離を [a,b]、受光面からを [c,d] とすると、接続線上での平面の位置は光源を0、受光点を1として [a/(a+d), b/(b+c)] に入る。平面内の各座標で両端の凸結合を調べ、全区間が矩形内部に入る場合だけ光源を除外する。分母は正なので比較を積和に直せる。4面が正確につながる灯具では、全接続が下側の開口の外に出るときも側面による遮蔽が分かる。影の端点を含む両境界箱を0.0005シーン単位拡張し、判定は±16の範囲に限定。これは実数での十分条件を室内スケールで試したもので、機種やスケールを問わない浮動小数点誤差の証明ではない。

光源別のビットを既存の面データの空き領域に格納。DXRは一様抽選と乱数消費を維持したまま影レイを省く。Vulkanは光源ループの先頭で除外する。直接光と反射後の照明に共通で適用。全光源が遮られた非発光面では、Vulkanの最後の間接照明の材質評価と、DXRの最後の接続・継続を省ける。未確定なら従来の追跡を続ける。

### 終端のレイが発光面に届くか

DXRの深度3では最後の交差から発光しか加算しない。全発光面の拡張境界箱と交差しない場合は最終探索そのものを省く。ほぼ平行な軸では区間を絞らない。光源候補に届き得るときは遮蔽物も含めて通常の最近接探索を行う。箱への命中だけで可視とは扱わない。光源と灯具の境界を1灯48バイトで格納する。Vulkanの間接1段は到達した非発光面でも直接光を評価するため、この打ち切りを移植すると寄与を失う。Vulkanでは灯具の開口判定も除算を使わない形に変更した。

## 測定方法

RTX 4070 Ti、Windows、MSVC 19.51 Release。3840×2160の中心標本を線形2×2平均したフルHD 4 spp相当。カメラの右方向に −0.032、−0.020、−0.008、0.008、0.020、0.032 と移動。姿勢固定、視点の再訪によるキャッシュなし。DXRのroomstillとVulkanのroomopeningsは光輸送の設定が異なる。各API内で比較する。

GPU常駐時のタイムスタンプ。各方式を同じプロセス内で対にし、seed 114で実行順を変える。DXRは暖機後96対。Vulkanは各6枚平均の24対から先頭2対を除いた22対。順序の割付はDXRが各対、Vulkanが2対ごと。画像は各起動の最後だけ読み戻す。FPS換算は時間の中央値の逆数で、読み込み、CPU表作成、AS構築、転送、画像縮小と表示を除く。VulkanのP95と達成数は6枚平均で、1枚ずつの締切達成は不明。

| 条件 | 基準→変更 ms | 対ごとの短縮率中央値 | FPS換算 | P95 ms | 5 ms以内 | 表の準備 ms |
|---|---:|---:|---:|---:|---:|---:|
| DXR Bathroom | 4.438→3.513 | +21.0% | 285 | 4.089 | 96/96 | 25.83 |
| DXR Kitchen | 3.845→3.169 | +17.6% | 316 | 3.739 | 96/96 | 92.30 |
| Vulkan Bathroom | 4.443→4.459 | −0.37% | 224 | 4.542 | 22/22 | 25.39 |
| Vulkan Kitchen | 5.651→5.665 | −0.70% | 177 | 5.768 | 0/22 | 79.59 |

[DXR](measurements/room-connections-dxr.json) は95/96対と93/96対で短縮。遅い測定も残した生平均の差でCPU表作成だけを償却する試算は28枚と138枚。6枚だけなら準備費込みで約20 msと88 ms増える。[Vulkan](measurements/room-connections-vulkan.json) は9/22対と6/22対でのみ短縮し、生平均も悪化。既定値を変更しない。

### 仮説を変えた経緯

* [DXR矩形](measurements/room-connections-panels-dxr.json)・[Vulkan矩形](measurements/room-connections-panels-vulkan.json)のみの試験ではKitchenの準備だけで約735 ms。除外は295,516組。実行時間の改善は一貫しなかった。
* [DXR灯具](measurements/room-connections-tubes-dxr.json)・[Vulkan灯具](measurements/room-connections-tubes-vulkan.json)は最大8分割のCPU並列化と4面の灯具判定を追加。Kitchenの準備は約81〜97 msになり、3灯で囲いを検出。全5,773,176組のうち313,457組を除外した。Bathroomは591,905組中1,220組。組数はシーン内の静的な判定数で、実際に飛ばしたレイ本数ではない。
* 上記2段階では最終レイの境界箱判定を使わなかった。sub1 #116の指摘を踏まえ、別起動の全追跡が約2倍変動した場合も基準値による補正で相殺できるとは仮定しない。段階間の絶対時間から個々の効果を断定しない。実行順の未観測分や将来の負荷に対する保証もない。

## 再現

[室内の前提](room-history.md)に従い、build-stereo-dxr で rt_room_dxr と rt_dxr、build-hybrid-preview-vulkan で rt_projected_vk と rt_nri_vk_gbuffer_probe を Release ビルド。DXRでは --roomstereo-connections または --roomstereo-terminal に移動列を指定し、対測定は末尾に -pair を付ける。Vulkanは roomconnections.spv に --room-openings --room-stereo --room-connections を併用。実際の引数は room_shutter.py を参照。旧試験のJSONは途中の比較記録で、下記コマンドは最終版を測る。

    python experiments/renderer-performance/room_connections.py dxr vulkan dxr-check vulkan-check dxr-terminal dxr-terminal-check
    cmake --build build-stereo-dxr --config Release --target rt_room_connection_tests rt_room_beam_tests
    ctest --test-dir build-stereo-dxr -C Release -R "^room_(connections|beams)$"

## 終端のみの比較と画質

[境界箱だけのDXR](measurements/room-connections-dxr-terminal.json)は、受光面表を作らず同じシェーダーに空の遮蔽情報を渡した。準備はBathroomで0.0348 ms、Kitchenで0.0269 ms。常駐時はそれぞれ5.762→4.553 ms、4.929→3.952 ms。対ごとの短縮率中央値は22.4%と19.0%、5 ms以内は88/96対と96/96対。基準自体が複合版の測定より遅く、絶対時間での勝者は決められない。境界箱だけでも改善が残るため、短い経路の第一候補はこちら。影の表を追加する独立の利益は確認できなかった。

[DXR複合版](measurements/room-connections-dxr-check.json)、[DXR終端のみ](measurements/room-connections-dxr-terminal-check.json)、[Vulkan](measurements/room-connections-vulkan-check.json)で移動列を巡回させ、全6位置を別々に終端として取得。各室で6種類の異なる画像を確認した。全36枚が対応する全追跡の線形HDRとSHA-256一致。終端のみの検証はDXR複合版の独立基準ハッシュを再使用。時間計測にこの検証実行は含めていない。既存のVulkan側の影レイ端点処理を含め、それぞれの基準との一致であって、異なる積分器間の一致を意味しない。
