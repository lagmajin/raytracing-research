# CPU Light Tree の全ゼロ power を早期判定

## 変更と等価性

Light Tree score は node power を最後に掛ける。root power が厳密に 0 なら、非負の emitter power の和である各 node power も 0 で、全 child score は有限 scene では 0 になる。従来の選択確率式は `a+b==0` の分岐から各段で `p=0.5` を使う。

root power が 0 の場合だけ score の幾何計算を省き、同じ `p=0.5` の tree walk を行う。枝ごとの乱数更新、PDF の積、統計カウンタも同じ値を保つ。root が正の通常 scene は従来経路を通る。

## CPU 比較

Intel Core i7-13700KF、Clang 22.1.3、Release。変更前 `9a5c372` と候補を別々にビルドし、4096 個の quad emitter と床を持つ合成 scene を `--light-sampling tree`、64×64、8 spp、seed 42、depth 3、1 worker で交互に21組描画した。

| scene | 旧版中央値 | 候補中央値 | ペア比中央値 | 候補が速いペア |
| --- | ---: | ---: | ---: | ---: |
| 全4096灯が黒色 | 28.701 ms | 22.572 ms | 0.782 | 21/21 |
| 全4096灯が白色の control | 44.106 ms | 44.451 ms | 1.010 | 5/21 |

黒色 scene の PFM SHA-256 は両版で `0BCE35F353D6B9921DC58CDB69772DE35F4763FAFD31CF2EBAECD78F3CD10D9A`。`light_weight_evaluations` は両版 729,960、影レイは両版 0。control の PFM も一致した。control は約1%遅い方向だが、対応ペアで5/21だけ短縮し、通常発光での差は測定ノイズ程度と判断した。

`light_tree` 回帰テストに全16灯 zero-power の確率、選択、統計確認を追加し pass。`rt_tests` も pass。大きな効果は全灯 zero-power の場合に限られ、混在灯や他のCPUでの効果は一般化していない。
