# 三角形 4 件をまとめる AVX2 プローブ

Issue #22 の次候補として、1 本のレイが 4 三角形を同時に判定する小さな AVX2 kernel を測った。既存の BVH とレンダラーは変更していない。球には既に 4 件の SIMD 判定があるため、ここでは床メッシュに多い三角形を選んだ。

## 正確性

基準は同じ順序で `Primitive::intersect` を全三角形に適用する通常スカラー走査。第 2 対照は事前計算した `FaceData` を使うスカラー走査。AVX2 版も三角形順を保ち、最終ヒット ID、距離、法線を基準と完全一致で照合した。

512 面・2048 面のそれぞれで、一次レイと固定二次方向を合わせた 12,288 本すべてに一致した。最後の面を除いた 511 / 2047 面でも同じレイ列で一致し、4 lane 端数処理を通した。最初の 16 面について頂点、辺、内部、面に平行なレイ 128 件も一致した。ランタイム AVX2 判定を通ってからだけ kernel を呼ぶ。未対応環境では測定をスキップする。

## 測定

Windows x64、Core i7-13700KF、MSVC 19.51、Release。固定した 64×64 の 2 spp カメラレイと、4,096 本の一様な拡散方向風レイを使用した。全三角形を各レイで走査し、BVH 構築、候補生成、色計算は含めない。30 processの各々で方式順を7回シャッフルし、全210回の内部走査時間の中央値を記録した。

|三角形|方式|走査 ms|packet / cached|
|---:|---|---:|---:|
|512|通常スカラー|51.600|—|
|512|FaceData スカラー|35.963|—|
|512|AVX2 4 面|13.326|0.371|
|2048|通常スカラー|206.211|—|
|2048|FaceData スカラー|147.036|—|
|2048|AVX2 4 面|54.284|0.369|

kernel の準備費は FaceData の作成 0.042 / 0.194 ms、packet 化 0.021 / 0.066 ms。FaceData は80 B/面、packet配列は128 B/面で、両方の合計は約100 KiB / 416 KiB。全標本は [triangle-packet.json](measurements/triangle-packet.json)。

## 範囲

全三角形を走査する条件では AVX2 kernel の面判定は FaceData スカラーの約 39% の時間だった。これは kernel の候補であり、レンダラー全体の高速化率ではない。現行 BVH は交差前に多くの面を棄却するため、この probe の全走査負荷は実際の葉候補数と一致しない。次の判断には BVH 葉の候補数・利用レーン率・packet 作成費を含めた独立比較が要る。

## BVH 葉で大きな三角形集合を測る

Issue #22 の葉probeを床グリッド16²〜128²（512〜32,768三角形）へ拡張した。Windows x64、Core i7-13700KF、MSVC 19.51 Release、AVX2倍精度。各sceneで同じ24,576本のレイを使い、BVH traversal込みの既存core、FaceDataを使う葉スカラー、葉packet4を各process内で順序をシャッフルして5回ずつ実行。30 paired processを測った。seedごとのpacket/scalar比は1未満がpacket側の短縮。

| grid | triangles | packet eligible / candidates | lane utilization | leaf storage | leaf build | scalar traversal ms | packet4 traversal ms | paired ratio median [range] |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 16² | 512 | 128 / 512 | 100% | 110,592 B | 0.063 ms | 18.966 | 18.818 | 0.948 [0.752, 1.185] |
| 32² | 2,048 | 512 / 2,048 | 100% | 442,368 B | 0.257 ms | 21.387 | 20.950 | 0.981 [0.791, 1.505] |
| 64² | 8,192 | 2,048 / 8,192 | 100% | 1,769,472 B | 1.067 ms | 22.358 | 22.868 | 0.996 [0.849, 1.303] |
| 128² | 32,768 | 8,192 / 32,768 | 100% | 7,077,888 B | 3.744 ms | 26.403 | 26.417 | 0.996 [0.615, 1.158] |

葉は4三角形単位に分かれ、全三角形候補がpacket対象でlaneは満杯だった。それでも30 paired runの比率範囲は全sceneで1をまたぎ、中央値もほぼ1。葉packet化による安定した速度向上はこの条件では確認できない。128²では準備費が3.744 ms、葉配列だけで約6.75 MiBへ増える。上表の時間はレイ走査の反復であり、この構築費を償却した描画全体の速度向上ではない。全scene/roundのデータは [bvh-leaf-packet.json](measurements/bvh-leaf-packet.json)。

### 逆数 determinant をBVH葉へ入れる

同じBVH traversalとレイ列に、通常packetと逆数determinant packetを入れて比較した。逆数版はleaf hitとdistanceが全24,576 rayで4sceneすべてcoreと一致。逆数版/通常packet時間比の30組中央値は16²/32²/64²/128²で1.003/1.003/1.022/1.016。50,000 draw paired bootstrap 95%区間は[0.980,1.041] / [0.943,1.039] / [0.981,1.068] / [1.000,1.070]。いずれも明確なBVH traversal高速化を示さず、葉判定外の費用に埋もれる。生値と全roundは同じJSONに保存した。

これは規則的な床と同じ固定レイ列に限る。実際の材質評価、変形更新、乱れた大規模mesh、複数worker、別CPUは未評価。packetのlane utilizationが100%でも、packet化を既定化する根拠にはならなかった。

## 共有 determinant の除算を一度にまとめる

AVX2 packet kernel は各4面で barycentric `s` と `q` を同じ determinant で割っていた。`1/det` を1回計算し2つの分子へ掛ける候補を加え、通常除算版と同じ面順・同じレイ列で比べた。交点距離の除算は両方で維持している。

| grid | triangles | normal packet ms | reciprocal-det ms | paired ratio median [50,000-draw bootstrap 95%] | paired min–max |
|---:|---:|---:|---:|---:|---:|
| 16² | 512 | 13.326 | 12.836 | 0.969 [0.954, 0.985] | 0.884–1.069 |
| 32² | 2,048 | 54.284 | 51.780 | 0.945 [0.941, 0.959] | 0.899–1.001 |

比は各方式の7回内部round中央値を同一process内で割り、その30 processの中央値。1未満が逆数版の短縮。これはこのkernel走査時間の約3〜6%で、構築やBVH全体の高速化率ではない。process比の再標本化区間はどちらも1未満だが、単一process比は両sceneで1を超える回があり試行間の揺れは残る。

完全走査レイ、1面除去tail、頂点/辺/面上/平行レイを含む24,704件で元のスカラー面交差と hit ID・距離・法線が全件完全一致した。ID不一致0、最大距離差0。determinantは同じdouble演算順で作り、FMAや精度は変更していない。区間・他の面配置・全renderの画質は未確認。[全試行](measurements/triangle-packet.json)。

### 面のスケールと細長さを振る

長さ尺度 `1e-3, 1, 1e3, 1e6` と細長さ比 `1e-2, 1e-4, 1e-6` の組を追加し、Scene parserが受理する11条件で検査した。各条件24,584 ray/edge照合すべてで逆数版はスカラー基準と完全一致（hit ID差0、距離差0）。最小の許容cross lengthは `1e-10`。非常に大きい座標への平行移動、parserが退化として拒む形状は対象外。[条件ごとの結果](measurements/triangle-packet-conditioning.json)。

## 再現

Visual Studio x64 開発者 PowerShell で Release の `build-x64/rtcore.lib` を用意して実行する。

```powershell
./tools/build_triangle_packet.ps1
./.venv/Scripts/python.exe tools/bench_triangle_packet.py
./tools/build_bvh_leaf_packet.ps1
./.venv/Scripts/python.exe tools/bench_bvh_leaf_packet.py
./.venv/Scripts/python.exe tools/bench_triangle_packet.py
```
