# 三角形 4 件をまとめる AVX2 プローブ

Issue #22 の次候補として、1 本のレイが 4 三角形を同時に判定する小さな AVX2 kernel を測った。既存の BVH とレンダラーは変更していない。球には既に 4 件の SIMD 判定があるため、ここでは床メッシュに多い三角形を選んだ。

## 正確性

基準は同じ順序で `Primitive::intersect` を全三角形に適用する通常スカラー走査。第 2 対照は事前計算した `FaceData` を使うスカラー走査。AVX2 版も三角形順を保ち、最終ヒット ID、距離、法線を基準と完全一致で照合した。

512 面・2048 面のそれぞれで、一次レイと固定二次方向を合わせた 12,288 本すべてに一致した。最後の面を除いた 511 / 2047 面でも同じレイ列で一致し、4 lane 端数処理を通した。最初の 16 面について頂点、辺、内部、面に平行なレイ 128 件も一致した。ランタイム AVX2 判定を通ってからだけ kernel を呼ぶ。未対応環境では測定をスキップする。

## AVX2 load の alignment

packet配列は`_mm256_load_pd`で読むため、各4-double配列の先頭を32-byte境界に置く必要がある。`Packet`を`alignas(32)`にし、alignmentとsizeが32-byte倍数であることを`static_assert`で固定した。probeでも`std::vector<Packet>::data()`を実行時検査する。MSVC Releaseのfocused runで報告値は32、`sizeof(Packet)`は512 B/4面のままで、24,704交差が基準と完全一致した。BVH mixed probeでも全4 fallback閾値・24,576 rayの一致を確認。既存の容量と演算順は変えず、alignment保証の性能効果は別途主張しない。

葉に4面未満のpacketがある場合は`faces.size()`から有効lane maskを作り、hit maskへANDしてからmetadataを読む。padding値や初期化内容に依存せず、3面leafなどの端数laneを除外する。BVH probeではmixed sceneのthreshold3もcoreと一致した。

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
| 16² | 512 | 128 / 512 | 100% | 110,592 B | 0.065 ms | 19.327 | 19.398 | 1.016 [0.745, 1.229] |
| 32² | 2,048 | 512 / 2,048 | 100% | 442,368 B | 0.286 ms | 20.788 | 20.377 | 0.981 [0.825, 1.101] |
| 64² | 8,192 | 2,048 / 8,192 | 100% | 1,769,472 B | 1.339 ms | 23.245 | 23.324 | 1.012 [0.819, 1.295] |
| 128² | 32,768 | 8,192 / 32,768 | 100% | 7,077,888 B | 3.913 ms | 26.708 | 27.929 | 1.039 [0.837, 1.355] |

葉は4三角形単位に分かれ、全三角形候補がpacket対象でlaneは満杯だった。それでも30 paired runの比率範囲は全sceneで1をまたぎ、中央値もほぼ1。葉packet化による安定した速度向上はこの条件では確認できない。128²では準備費が3.744 ms、葉配列だけで約6.75 MiBへ増える。上表の時間はレイ走査の反復であり、この構築費を償却した描画全体の速度向上ではない。全scene/roundのデータは [bvh-leaf-packet.json](measurements/bvh-leaf-packet.json)。

### 逆数 determinant をBVH葉へ入れる

同じBVH traversalとレイ列に、通常packetと逆数determinant packetを入れて比較した。逆数版はleaf hitとdistanceが全24,576 rayで4sceneすべてcoreと一致。逆数版/通常packet時間比の30組中央値は16²/32²/64²/128²で1.003/1.003/1.022/1.016。50,000 draw paired bootstrap 95%区間は[0.980,1.041] / [0.943,1.039] / [0.981,1.068] / [1.000,1.070]。いずれも明確なBVH traversal高速化を示さず、葉判定外の費用に埋もれる。生値と全roundは同じJSONに保存した。

これは規則的な床と同じ固定レイ列に限る。実際の材質評価、変形更新、乱れた大規模mesh、複数worker、別CPUは未評価。packetのlane utilizationが100%でも、packet化を既定化する根拠にはならなかった。

### 葉の低稼働時にスカラーへ戻す

不規則な320三角形sceneと、320三角形 + 160球 + 160 quadの混在sceneを各3 seedで作り、30 paired process/scene seedでpacket閾値を比較した。閾値はpure-triangle leafでpacketを実行する最小三角形数。以下の候補数は三角形320件のうちpacketに入る数で、lane利用率は4-wide lane枠に対する値。

| scene | threshold1 packet candidates / lane | threshold2 scalar fallback / lane | threshold3 fallback / lane | threshold4 fallback / lane | t2/t1 ratio median | t3/t1 | t4/t1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| irregular, 3 seeds | 320 / 0.748–0.777 | 0–2 / 0.748–0.777 | 48–62 / 0.849–0.861 | 180–200 / 1.000 | 0.999 | 1.017 | 1.007 |
| mixed, 3 seeds | 79–85 / 0.705–0.708 | 236–242 / 0.705–0.724 | 254–260 / 0.803–0.833 | 296–304 / 1.000 | 0.997 | 0.980 | 1.004 |

比はthreshold方式/all-packet方式で1未満がfallback側の短縮。各値は3 generation seedのprocess比中央値の中央値。30 process比の最小–最大はirregularでthreshold2/3/4が0.797–1.346 / 0.824–1.726 / 0.832–1.381、mixedで0.533–1.248 / 0.545–1.201 / 0.503–1.514と広い。閾値3/4はlane利用率を上げる代わりに不規則sceneで最大200、mixed sceneで最大304 triangleをscalarへ戻すが、時間短縮の方向はseedで揃わない。全閾値は24,576 rayでcore hit ID・距離・法線と一致した。よってこのBVH葉probeでは低稼働fallbackの汎用閾値を選べない。[mixed条件と全試行](measurements/bvh-leaf-packet-mixed.json)。

### 葉packetの重複FaceDataを省く

従来の葉はAVX2 packet（128 B/triangle）に加え、scalar fallback用の `FaceData` と ID（88 B/triangle）を複製していた。一方、BVH構築後にはscene全体の `faceData` がすでにある。比較版は葉側にIDとhit normalだけ（`CompactFace` 32 B/triangle）を置き、scalar fallbackはsceneの既存FaceDataを参照する。packet演算、レイ列、BVHは同じ。全モードのhit ID・距離・法線をcoreと照合し、threshold1〜4も一致した。

Core i7-13700KF / MSVC 19.51 Release / AVX2 double。gridごとに同じ24,576 raysで30 paired process、全packet4とcompact packet4を交互順に測定した。比はcompact/fullで、1未満がcompact側の短縮。区間はpaired ratioの平均に対する50,000回bootstrap 95%。

| grid | triangles | full / compact leaf storage | packet ms full / compact | ratio median [bootstrap 95%] | ratio range | leaf build ms full / compact |
|---:|---:|---:|---:|---:|---:|---:|
| 16² | 512 | 110,592 / 81,920 B | 21.537 / 20.910 | 0.978 [0.959, 1.022] | 0.840–1.213 | 0.076 / 0.053 |
| 32² | 2,048 | 442,368 / 327,680 B | 22.636 / 22.138 | 0.997 [0.972, 1.099] | 0.858–1.818 | 0.336 / 0.217 |
| 64² | 8,192 | 1,769,472 / 1,310,720 B | 25.605 / 25.314 | 0.974 [0.959, 1.047] | 0.863–1.486 | 1.213 / 0.879 |
| 128² | 32,768 | 7,077,888 / 5,242,880 B | 29.755 / 29.163 | 1.010 [0.953, 1.041] | 0.632–1.213 | 4.276 / 3.663 |

metadata削減で葉専用storageは全条件で25.9%減った。再測定後は4サイズすべてで時間比bootstrap区間が1を含み、速度優位を確認できない。これは単一scene規則格子のleaf traversal loopであり、描画全体の速度効果ではない。build時間も短くなったが、旧版は葉用FaceDataを再計算し、compact版は構築済みscene配列からnormalを参照するため、これは配置だけの差ではない。変形meshの再構築、別CPU、複数workerは未評価。[paired全データ](measurements/bvh-leaf-packet-layout.json)。

### determinantを保存せず葉走査で再計算する

compact packetの各laneが持つ `uu, uv, vv` から `det = uu*vv - uv*uv` をAVX2で再計算し、4-laneあたり32 Bのdet配列を省く版も比較した。Packet本体は512→480 B/4面。leaf専用storageは160→152 B/triangleとなり、既存compact版より5.0%減る。32,768面では5,242,880→4,980,736 B、256 KiBの削減。

Core i7-13700KF / MSVC 19.51 Release / AVX2 double、同じ24,576 rays、各grid 30 paired processで実行順を交互化した。比は再計算/保存。区間はpaired ratio平均の50,000回bootstrap 95%。全24,576 rayでhit ID・距離・法線が一致し、threshold1〜4も一致した。

| grid | triangles | saved / recomputed storage | packet ms saved / recomputed | ratio median [bootstrap 95%] | ratio range |
|---:|---:|---:|---:|---:|---:|
| 16² | 512 | 81,920 / 77,824 B | 20.759 / 21.211 | 1.021 [0.993, 1.108] | 0.814–1.726 |
| 32² | 2,048 | 327,680 / 311,296 B | 21.687 / 21.764 | 1.000 [0.969, 1.172] | 0.820–2.630 |
| 64² | 8,192 | 1,310,720 / 1,245,184 B | 23.869 / 24.168 | 0.996 [0.990, 1.092] | 0.877–1.554 |
| 128² | 32,768 | 5,242,880 / 4,980,736 B | 29.176 / 29.502 | 1.014 [0.998, 1.066] | 0.870–1.239 |

全4サイズでbootstrap区間が1を含み、実行時間の改善は確認できなかった。これは32 Bを節約する代わりにlaneごとにベクトル乗算2回と減算を増やす交換であり、このCPU・規則grid・leaf traversal loopでは追加演算を回収できる速度差を示さない。別CPU、変形後の再構築、全描画は未評価。[paired全データ](measurements/bvh-leaf-packet-det.json)。

### per-leaf AoSoA4とscene-wide SoA

次に、leafごとに4面のAoSoA packetとID/normalを持つ形に対し、三角形属性をBVH orderでscene-wide SoAへ一度だけ並べる方式を比較した。SoA版は16本の属性配列と、BVH order位置から三角形配列indexを引く`uint32_t` prefixを持つ。leaf内の4 laneは連続だがprefix値は常に4倍数とは限らないため、AVX2 `_mm256_loadu_pd`を使う。hit後のprimitive IDはscene orderから復元し、normalは既存face cacheを参照する。計測にはこのmappingとunaligned loadを含む。

Core i7-13700KF / MSVC 19.51 Release / AVX2 double、同じ24,576 rays、各grid30 paired process。比はscene-wide SoA/per-leaf packetで1超がSoA側の遅さ。leaf storageには配列capacityとprefix capacityを含む。

| grid | triangles | packet ms compact / SoA | ratio median [bootstrap 95%] | storage B compact / SoA | build ms compact / SoA |
|---:|---:|---:|---:|---:|---:|
| 16² | 512 | 19.289 / 21.577 | 1.112 [1.075, 1.175] | 81,920 / 67,616 | 0.055 / 0.017 |
| 32² | 2,048 | 21.200 / 23.518 | 1.094 [1.061, 1.144] | 327,680 / 270,368 | 0.198 / 0.074 |
| 64² | 8,192 | 22.862 / 24.992 | 1.067 [1.055, 1.146] | 1,310,720 / 1,081,376 | 0.798 / 0.398 |
| 128² | 32,768 | 28.871 / 30.779 | 1.083 [1.018, 1.134] | 5,242,880 / 4,325,408 | 3.056 / 1.571 |

SoAはstorageを17.5%減らしpacking/build時間も短くしたが、規則gridのleaf traversalは6.7〜11.2%遅く、bootstrap区間は1より上だった。prefixからprimitive indexを戻す処理とunaligned loadが含まれるため、配列配置だけの費用ではない。不規則meshとmixed sceneのpaired時間は次節で測る。全renderは未評価。[規則gridの全データ](measurements/bvh-leaf-packet-soa.json)。

### 不規則・mixed sceneでglobal SoAを確認

320個の不規則triangleだけのsceneと、同じ320 triangleに160 sphere・160 quadを加えたsceneをそれぞれ3 generation seedで作成した。各seedでcompact leaf packetとglobal SoAを30 paired process、同じ24,576 rays、同じ方式順で比較した。両方式とも全ray・threshold1〜4でcore hit ID、距離、法線に完全一致。

| scene | seed | packet ms compact / SoA | ratio median [bootstrap 95%] | ratio range | storage B compact / SoA | build ms compact / SoA |
|---|---:|---:|---:|---:|---:|---:|
| irregular | 11 | 21.226 / 25.056 | 1.174 [1.155, 1.243] | 0.996–1.627 | 62,976 / 42,272 | 0.041 / 0.011 |
| irregular | 23 | 22.058 / 24.303 | 1.122 [1.078, 1.154] | 0.776–1.366 | 64,512 / 42,272 | 0.039 / 0.012 |
| irregular | 37 | 21.526 / 24.331 | 1.146 [1.116, 1.197] | 0.970–1.516 | 65,024 / 42,272 | 0.037 / 0.009 |
| mixed | 11 | 30.520 / 30.620 | 1.025 [0.991, 1.057] | 0.864–1.297 | 101,376 / 43,552 | 0.057 / 0.013 |
| mixed | 23 | 30.586 / 31.058 | 1.016 [0.994, 1.061] | 0.837–1.209 | 103,936 / 43,552 | 0.060 / 0.014 |
| mixed | 37 | 30.076 / 30.482 | 1.021 [0.992, 1.061] | 0.812–1.230 | 100,352 / 43,552 | 0.059 / 0.014 |

不規則sceneではSoA traversalが12〜17%遅く、3 seedすべてのbootstrap区間が1を上回った。mixed sceneではSoAの中央値は1.6〜2.5%遅いが区間は1を含み、速度差を確定できない。一方、storageは不規則sceneで32.9〜35.0%、mixedで56.6〜58.1%減った。build時間は全seedでSoAが短いが、BVH構築は含まない。このCPUではSoAの容量/build利点とleaf query時間の交換がscene構成に依存し、不規則triangleではqueryが一貫して遅く、mixedでは差を判別できなかった。[paired全データ](measurements/bvh-leaf-packet-soa-mixed.json)。

### per-leaf AoSoA4/8/16 blockを比較する

4 triangleごとのAVX2 kernelを保ったまま、triangle-containing leafの4-lane groupを幅4/8/16のaligned blockへ配置した。幅8/16では隣接するleaf groupがblock内に並ぶが、各leafは従来どおり自身の4 laneだけを読む。scene-wide SoAと異なり、leafからblock/offsetを引く`uint32_t`表を追加する。各blockはlane幅に比例して大きくなる一方、合計格納量はtriangle数×512 Bとleaf参照表で決まり、幅を増やしてもpaddingは増えない。

Core i7-13700KF / MSVC Release / AVX2 double。grid 16²〜128²、同じ24,576 rays、各grid 30 paired process。幅の起動順と7 kernel mode順をseedごとにshuffleした。全rayでhit ID・距離・法線、threshold1〜4がcoreと一致。比はAoSoA幅/幅4、1超が遅い。区間はpaired ratio平均の50,000回bootstrap 95%。storageはpayloadとleaf参照表のcapacityを含む。

| grid | triangles | packet ms width4 / 8 / 16 | ratio median 8/4 [95%] | ratio median 16/4 [95%] | storage B 4 / 8 / 16 | build ms 4 / 8 / 16 |
|---:|---:|---:|---:|---:|---:|---:|
| 16² | 512 | 20.613 / 21.241 / 21.064 | 1.020 [1.005, 1.077] | 1.003 [0.998, 1.070] | 66,580 / 66,580 / 66,580 | 0.023 / 0.024 / 0.024 |
| 32² | 2,048 | 22.838 / 23.179 / 22.874 | 1.029 [0.985, 1.066] | 0.992 [0.965, 1.011] | 266,260 / 266,260 / 266,260 | 0.095 / 0.089 / 0.083 |
| 64² | 8,192 | 25.869 / 25.486 / 24.972 | 1.012 [0.981, 1.074] | 0.965 [0.945, 1.004] | 1,064,980 / 1,064,980 / 1,064,980 | 0.330 / 0.334 / 0.335 |
| 128² | 32,768 | 30.687 / 31.816 / 30.798 | 1.024 [0.988, 1.061] | 1.000 [0.953, 1.037] | 4,259,860 / 4,259,860 / 4,259,860 | 1.556 / 1.664 / 1.477 |

幅8のmedianは全gridで幅4より1.2〜2.9%遅く、幅16はgridにより1.0〜3.5%速い/遅い範囲だったが、全てのbootstrap区間が1を含む。したがって速度差は確認できない。幅を増やしても容量削減はなく、leaf参照表分だけ幅4 packet payloadより増える。block間でleaf groupが近接していても、この単一ray traversalではcache sharingの測定可能な利益は出なかった。別CPU、複数ray traversal、全renderは未評価。[全paired標本](measurements/bvh-leaf-aosoa.json)。
### 294,912 triangleの地形でもAoSoA幅を確認する

前節の規則gridより大きいworking setとして、384×384セル（294,912 triangles）の波状地形と既存の36灯sceneを合わせ、幅4/8/16を30 paired processで比較した。各processで24,576 rays、幅順と7 kernel mode順をshuffleし、3方式間でnode/leaf/candidate数を照合した。全ray・threshold1〜4でhit ID・距離・法線がcoreと一致した。

| triangles | packet ms width4 / 8 / 16 | ratio median 8/4 [95%] | ratio median 16/4 [95%] | storage B 4 / 8 / 16 | build ms 4 / 8 / 16 |
|---:|---:|---:|---:|---:|---:|
| 294,912 | 158.386 / 148.806 / 163.020 | 1.030 [0.959, 1.085] | 1.059 [0.973, 1.108] | 48,856,252 / 48,856,252 / 48,857,276 | 18.798 / 18.618 / 18.402 |

比はprocessごとのAoSoA幅/幅4比の中央値と、その平均に対するpaired bootstrap 95%区間。大きいsceneでも全区間が1を含み、速度差を確定できなかった。幅16のstorageは最後のblock paddingで1,024 B増えたが、48.9 MB中ではごく小さい。build中央値も幅間で0.4 ms以内だった。今回はsceneを使ったleaf traversal loopであり、シーン構築、画面render、ray種別ごとのqueue/fallbackは測っていない。[paired全標本](measurements/bvh-leaf-aosoa-large.json)。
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
./tools/build_bvh_leaf_packet_layout.ps1
./.venv/Scripts/python.exe tools/bench_bvh_leaf_packet_layout.py
./.venv/Scripts/python.exe tools/bench_bvh_leaf_packet_det.py
./tools/build_bvh_leaf_aosoa.ps1
./.venv/Scripts/python.exe tools/bench_bvh_leaf_aosoa.py
./.venv/Scripts/python.exe tools/bench_bvh_leaf_aosoa_large.py
./tools/build_bvh_leaf_soa.ps1
./.venv/Scripts/python.exe tools/bench_bvh_leaf_soa.py
./.venv/Scripts/python.exe tools/bench_bvh_leaf_soa_mixed.py
./.venv/Scripts/python.exe tools/bench_triangle_packet.py
```
