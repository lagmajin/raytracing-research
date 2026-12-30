# 全画面の影レイ二分とセル別光源候補

[shocker氏の解説](https://speakerdeck.com/shocker_0x15/scan-with-decoupled-look-back-and-onesweep-radix-sort)と[Onesweep](https://arxiv.org/abs/2206.01784)から、桁の分類と書き出しを一回にまとめる発想を適用。radix は各64レーンの局所順位と全画面の両端カーソルを使い、方向Xの符号で影レイの画素IDを散布する。前側a本、後側b本なら a+b は画素数以下。後側は末尾から逆に読む。別グループの完了をポーリングしない。安定な多桁ソートやDecoupled Look-backは使わない。追加のatomicと消費時の間接参照がある。

[GfxExpのセル更新](https://github.com/shocker-0x15/GfxExp/blob/b3303826086fe2ef3a606aabc5ebbec74443accd/regir/gpu_kernels/build_cell_reservoirs.cu)は8フレームを超えて未参照のセルを省く。今回はサンプル単位の遅延生成を試した。最終バウンスだけ、半単位セルの中心で光源2候補から1灯を重み付き抽選する。grid は2048スロットにセル座標と標本番号と光源IDを一括公開し、未参照セルの更新とヒット時の再評価を省く。同時ミスでは重複計算し得る。rebuild は同じ提案を毎回再計算。both は grid と radix。時間履歴は持ち越さない。

光源数Nが2～128かつ各座標の絶対値が16未満で適用。候補灯の選択確率は15/(16N)+1/16、他は15/(16N)。通常の一様抽選の寄与に1/(N×選択確率)を掛ける。連続一様乱数を仮定した条件付き期待値の補正で、有限精度での不偏性の証明ではない。初版は短縮タグの衝突で同一seedでも画像が変わり、混合率25%ではDXR KitchenのMSEが約1.55。全座標をタグに格納し、混合率を6.25%に下げた。

## RTX 4070 Ti 621.47、Windows Release

Kitchen 1920×1080、動的格子512角は補助光を1つ追加し、movedでは青い板の一部をX方向に1/256移動した。各姿勢は別プロセスで固定。動きながらのAS更新や履歴の検証は含まない。深度3、8 sppの常駐GPUタイムスタンプで最初の2標本を除いた中央値を正逆2巡で平均。単位はms/標本。ロード・AS構築・初期化・読み戻し・保存を除く。VRAMはデバイスローカル使用量の観測値。比較用にbaseも作業域を確保（DXR 20 KiB、VK 80 KiB）。参照は同じAPI・seedの32 spp、線形PFM全RGBのMSE。標本が一部共通で、独立参照による収束評価は未実施。

|API 姿勢|方式|ms/標本|MSE|MiB|
|---|---|---:|---:|---:|
|dx kitchen|base|10.6481|0.5163492|980.90|
|dx kitchen|radix|10.8083|0.5163492|980.90|
|dx kitchen|rebuild|10.5769|0.5321061|980.90|
|dx kitchen|grid|11.0024|0.5321061|980.90|
|dx kitchen|both|11.4409|0.5321061|980.90|
|dx dynamic|base|0.3924|0.0111370|107.15|
|dx dynamic|radix|0.3860|0.0111370|107.15|
|dx dynamic|rebuild|0.3968|0.0111397|107.15|
|dx dynamic|grid|0.4101|0.0111397|107.15|
|dx dynamic|both|0.4180|0.0111397|107.15|
|dx moved|base|0.3976|0.0110765|107.15|
|dx moved|radix|0.4076|0.0110765|107.15|
|dx moved|rebuild|0.4040|0.0110824|107.15|
|dx moved|grid|0.4173|0.0110824|107.15|
|dx moved|both|0.4204|0.0110824|107.15|
|vk kitchen|base|25.1445|0.5203943|651.61|
|vk kitchen|radix|22.3770|0.5203943|651.61|
|vk kitchen|rebuild|23.8491|0.5374385|651.61|
|vk kitchen|grid|23.6503|0.5374385|651.61|
|vk kitchen|both|26.2708|0.5374385|655.86|
|vk dynamic|base|1.1510|0.0111371|128.86|
|vk dynamic|radix|1.2064|0.0111371|128.86|
|vk dynamic|rebuild|1.4858|0.0111329|128.86|
|vk dynamic|grid|1.0720|0.0111329|128.86|
|vk dynamic|both|1.6559|0.0111329|133.11|
|vk moved|base|1.1952|0.0110766|128.86|
|vk moved|radix|1.2037|0.0110766|128.86|
|vk moved|rebuild|1.0742|0.0110748|128.86|
|vk moved|grid|1.1572|0.0110748|128.86|
|vk moved|both|1.1720|0.0110748|133.11|

## 採否

[DXR](measurements/grid-wave-dx.json)・[Vulkan](measurements/grid-wave-vk.json)でbaseとradix、rebuildとgridとbothはそれぞれ全PFMバイト一致。DXRは姿勢で速度の優劣が逆転。gridはKitchenで両APIの誤差が増え、動的でも速度が不安定。既定値は維持。

Vulkan Kitchenだけ分類をselectedに採用。[追加3組](measurements/grid-wave-confirm.json)を含む計5組の8標本合計平均で199.150→187.312 ms（5.94%短縮）。うち最小差は0.073 ms。最後のselected確認では合計199.405→197.946 ms、標本中央値は25.063→25.554 msに悪化した。常時の改善は保証できない。

再現は[前回](direct-records.md)と同じビルド・シーン配置で experiments/renderer-performance/grid_wave.py を build、bench dx、bench vk、confirm、selected vk kitchen、vk kitchen base の順で実行。最後の2回は標準出力から記録。RT_GRID_WAVE はこのビルドのシェーダー接頭辞を指定し、通常の --path-global に限定する。tests/grid_wave_math.py で端数、空キュー、片側のみ、混合確率を確認。sub1の最新SHAは654c8c08で直近に関連する変更を確認できず、未検討区間は維持。
