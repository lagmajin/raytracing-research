# NILEの2点専用版と明部保護

[続報：Nsightで測ったRT待ち](nile-fast.md)

[前回](nile-transport.md)と同じRTX 4070 Ti、621.47、Windows Release、Kitchen 1080p、動的2種512角。
[全測定](measurements/nile-pair.json)。2標本、深度指定4、通常版64標本を参照。
API間は積分器と動的形状が異なる。GPU常駐で冒頭2回を除きDXRは更新込み30回、Vulkanは64回。
表はseed 42と87173で順序を逆転した各中央値・P95の平均、線形RGB MSEの平均。時間はms。

|API|scene|方式|中央値|P95|MSE|
|---|---|---|---:|---:|---:|
|vk|kitchen|base|14.0800|20.8527|0.358504|
|vk|kitchen|nile|14.2274|28.0098|0.254914|
|vk|kitchen|nilepair|12.3708|16.7598|0.254914|
|vk|kitchen|nileguard|12.0393|21.6433|0.163659|
|vk|kitchen|nileprotect|12.2461|28.5965|0.165868|
|vk|dynamic|base|0.3559|0.3616|0.011131|
|vk|dynamic|nile|0.3629|0.3673|0.011284|
|vk|dynamic|nilepair|0.3676|0.3744|0.011284|
|vk|dynamic|nileguard|0.3629|0.3671|0.011284|
|vk|dynamic|nileprotect|0.3658|0.3710|0.011284|
|vk|tiled|base|0.3753|0.3795|0.010001|
|vk|tiled|nile|0.3838|0.3915|0.010128|
|vk|tiled|nilepair|0.3866|0.3942|0.010128|
|vk|tiled|nileguard|0.3856|0.3934|0.010128|
|vk|tiled|nileprotect|0.3884|0.3961|0.010128|
|dxr|kitchen|base|18.6660|20.6266|0.748422|
|dxr|kitchen|nile|17.1087|20.0614|0.747610|
|dxr|kitchen|nilepair|19.5712|27.0644|0.747610|
|dxr|kitchen|nileguard|19.6810|22.9488|0.730619|
|dxr|kitchen|nileprotect|18.3690|20.2653|0.732175|
|dxr|dynamic|base|1.3975|1.8025|0.031331|
|dxr|dynamic|nile|1.3709|2.1365|0.028808|
|dxr|dynamic|nilepair|3.1373|4.4532|0.028808|
|dxr|dynamic|nileguard|1.3627|1.7374|0.028808|
|dxr|dynamic|nileprotect|3.1926|3.8810|0.028808|
|dxr|tiled|base|1.4308|1.8853|0.029434|
|dxr|tiled|nile|1.4188|1.9856|0.027251|
|dxr|tiled|nilepair|1.4149|1.7659|0.027251|
|dxr|tiled|nileguard|1.3737|1.7317|0.027251|
|dxr|tiled|nileprotect|1.2961|1.6443|0.027251|

## 原因の切り分けと選択

nilepair は格子番号0と1を特殊化。30座標の先頭列はすべて0x80で、Bayer配置の両軸が半周期ずれる。
23ビット整数上では半周期を加えて折り返す処理が最上位ビット反転と等価。
DXRは固定2 spp専用、Vulkanは後続番号で汎用計算へ戻す。両APIの両seed、全シーンでnileと出力が一致。

- DXR Kitchenのseed 42でbaseからnileへ影レイ5261949→5259793、バウンス11633784→11633441。
  量の増加では説明できない。DXC -dumpbinでtri.nileの表アドレス計算4か所がtri.nilepairではゼロ。
  同じレイ数で初回は遅く、順序を反転した再試験は17.62→16.55、17.04→18.63 msと不安定。
  初回専用版は開始4回が約40〜49 ms。前回のbase比の遅延も再現せず。表参照が主因という仮説は支持されない。
  クロック、他負荷、レジスタ・探索待ちの寄与は未分離。DXILの差を実機命令数とみなさない。
- Vulkan Kitchenの再試験は128回でP95が22.57→13.20、13.90→13.27 ms。
  2巡とも両seedで中央値とP95が改善したためKitchenのNILE選択時だけnilepairを採用。
  DXRは従来nile。動的2種は安定した優位性なし。全体既定は維持。
  選定後の再描画もnileと一致。Vulkan 12.16、DXR 16.81 ms。
- nileguard は従来の間接光圧縮。nileprotect は2点版に加え、直接成分の最大チャネルが1以上なら圧縮しない。
  画素ごとのVulkanと経路ごとのDXRで保護単位は異なる。参照2枚（seed 743、93011）でともに輝度1超、
  差が平均の15%未満、発光面の平坦値16.032±0.01を除く領域を安定明部の目安にした。
  これは評価用でシェーダーは参照不要。圧縮で変化した延べ明部はVulkan 1192→577、DXR 3249→2830。
  圧縮して参照平均を下回った延べ画素は14→14、327→296。真の反射の完全識別はできず有偏。
  VulkanのP95も悪化したので両APIで実験オプションに限定。動的試験では圧縮の画質効果なし。

## 再現

前回と同じ入力およびビルドで experiments/renderer-performance/nile_pair.py を
vk、dxr、highlights、confirm、report、selected vk、selected dxr の順で実行。
DXRは --clas-nilepair または --clas-nileprotect。VulkanはRT_NILE_ALLとRT_NILE_PAIRを定義し、
保護付き圧縮時のみRT_INDIRECT_TAILとRT_KEEP_BRIGHTを追加する。
