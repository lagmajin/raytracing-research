# 4 ray × 1 node のAVX2 traversal probe

既存AVX2 BVH8は1 rayで8 child boundsを同時判定する。別案として、4 ray laneがそれぞれ現在位置のbinary BVH nodeを持ち、4個の異なるnode boundsをgatherしてAVX2で判定するprobeを追加した。laneごとのstackとclosest distanceを持ち、leaf primitive testは既存Sceneと同じ交差関数を使う。BVH構築・primitive配列・レイは同一で、single-ray binary traversalと既存BVH8 traversalの双方にhit ID・距離・法線を完全照合する。

## 条件

Core i5-13600KF / Visual Studio 2026 Release、MSVC x64、AVX2 double、単一thread。Cornell、36灯scene、294,912 triangleの波状terrain+36灯を使い、各sceneで16,384 camera ray（64²×4 sample）と8,192 seeded random rayを別々に処理した。30 process pair、process内は各方式5 traversalを7回交互順で測定し、その7回平均をprocess値にした。比はpacket4 / 対象方式。1未満がpacket4の短縮。95%区間は30 paired ratio meanの50,000回bootstrap。

| scene | ray class | active node-lane fill | binary scalar ms | 4-ray packet ms | BVH8 ms | packet / binary [95%] | packet / BVH8 [95%] |
|---|---|---:|---:|---:|---:|---:|---:|
| Cornell | camera | 100.0% | 17.045 | 15.474 | 9.160 | 0.856 [0.842, 0.931] | 1.596 [1.511, 1.693] |
| Cornell | random | 58.7% | 6.033 | 6.610 | 4.502 | 1.167 [1.097, 1.242] | 1.529 [1.468, 1.649] |
| 36灯 | camera | 97.8% | 25.074 | 22.071 | 12.857 | 0.889 [0.844, 0.931] | 1.697 [1.604, 1.777] |
| 36灯 | random | 81.6% | 17.508 | 19.609 | 9.540 | 1.117 [1.065, 1.143] | 2.029 [1.927, 2.094] |
| terrain | camera | 86.6% | 107.710 | 107.188 | 66.261 | 0.976 [0.951, 0.995] | 1.579 [1.544, 1.636] |
| terrain | random | 68.3% | 120.737 | 121.736 | 77.966 | 1.003 [0.991, 1.052] | 1.561 [1.520, 1.642] |

active node-lane fillはnode処理roundごとの有効ray lane数を4 lane slotsで割った値。camera rayは近いsampleを隣接laneへ置くためfillが86.6〜100%で、packet4はbinary scalarより6〜24%短かった。一方、4-ray kernelは異なるnodeのbounds gather、rayごとのstack維持、BVH8で行う2段collapseの欠如を含み、既存BVH8より全条件で50〜88%長かった。random raysはpacket4がbinary scalarより2.7〜7.7%遅く、fillも58.7〜81.6%に留まる。lane fillが高いことだけではAVX2 BVH8を超える根拠にならない。

各processで全generated rayのhit ID・距離・normalがbinary scalar、4-ray packet、BVH8の三方式で完全一致した。さらにroot AABBの軸parallel rayとpacket端数1〜12 rayを照合した。全てのbenchmark ray groupは4の倍数なので、表のnode-lane fillは階層内のlane activityを示し、stream tailのpaddingは表していない。

このprobeはAVX2 across raysの成立性確認で、material shading、shadow any-hit、multi-threadingは含まない。binary scalarへの短縮も描画時間への短縮ではない。

## ray grouping費を含める

4-bit Morton keyのstable counting partitionを追加し、方向、原点、方向primary+原点secondaryの順にrayを並べた。計時にはkey計算、partition、gather、4-ray traversal、hit scatterを含む。scratch capacityは8,192 rayで1,245,184 B、16,384 rayで2,424,832 B。

camera streamは元から近接sampleが続き、どのsceneでもraw packetのnode-lane fillが最も高い（86.6〜100%）。sorting後は同等以下で、全3 sceneで処理時間が増えた。random streamではorigin/combined sortがCornell 58.7→66.2%、many_lights 81.6→84.2%、terrain 68.3→73.4%までlane fillを上げた。時間比はsorted packet/BVH8でそれぞれ1.94/2.36/1.42。95% paired-bootstrap区間は全て1を上回り、scratchとscatter費を含めたsortは既存BVH8に追いつかない。大規模terrainのcombined sortはraw packet binaryより約5%短いが、BVH8より41.6%長かった。

この4-bit Morton groupingではlane fillの上昇を時間短縮へ変換できなかった。別key、windowed grouping、より重いleaf/shadingを含むrenderでは結果が異なる可能性があるが、現時点では採用候補にしない。[sortを含む全標本](measurements/bvh-ray-packet.json)。

## 生存 lane が減ったら scalar traversal へ切り替える

4-ray traversalでstackが残るlane数が閾値を下回った時点から、残りのnodeとprimitiveをlaneごとにscalar処理するfallbackを追加した。しきい値2/3/4を、同一binary SAH BVHのscalar traversalとBVH8に対して比較した。Core i5-13600KF / MSVC Release / AVX2、各scene・ray class 30 process pair。各processでは5回のtraversalを11回、方式の順番を交互に変えて計測した。表はfallback / binary scalar時間比のmedianとpaired-bootstrap 95%区間。

| scene | ray class | threshold 2 | threshold 3 | threshold 4 |
|---|---|---:|---:|---:|
| Cornell | camera | 0.821 [0.808, 0.850] | 0.823 [0.816, 0.866] | 0.835 [0.814, 0.865] |
| Cornell | random | 1.028 [1.005, 1.058] | 0.914 [0.895, 0.943] | 0.900 [0.891, 0.939] |
| 36灯 | camera | 0.780 [0.781, 0.816] | 0.768 [0.773, 0.821] | 0.766 [0.766, 0.803] |
| 36灯 | random | 1.041 [1.040, 1.067] | 0.996 [0.984, 1.018] | 0.961 [0.953, 0.984] |
| terrain | camera | 0.918 [0.916, 0.942] | 0.906 [0.897, 0.929] | 0.903 [0.895, 0.924] |
| terrain | random | 0.959 [0.956, 0.999] | 0.939 [0.929, 0.963] | 0.969 [0.958, 0.996] |

しきい値3はrandom rayでCornellを約8.6%、terrainを約6.1%短縮したが、36灯は区間が1を含む。しきい値2はCornellと36灯のrandom rayでscalarより遅く、しきい値4はterrain randomでしきい値3より遅かった。cameraでは4 laneが最後まで残る束もあり、Cornellではfallbackが0回でもしきい値判定だけで僅かな計時差が生じる。切り替え判定を入れれば常に得とはならない。

fallback方式も全条件でBVH8より遅く、fallback / BVH8時間比のmedianは約1.25〜1.90。したがって採用する既定動作ではなく、binary treeをray packet traversalするときに低稼働laneをscalarへ退避する候補としてのみ残す。比較はintersection loopで、ray sorting、shading、multi-threading、full renderを含まない。全標本と発火回数は[測定JSON](measurements/bvh-ray-fallback.json)、再現スクリプトは `tools/bench_bvh_ray_fallback.py`。

## レイ逆数の先計算はray packetで得か

AVX2 BVH8にある「rayごとに `1/d` を作り、各nodeではbound差との乗算にする」方法を、4-ray packetの箱判定へ移した。基準kernelはnodeごとに3軸・両端の除算を実行する。逆数kernelはbundle開始時に最大12個の逆数を作り、nodeごとに積を計算し、積の丸め誤差を含む幅を区間の両端へ加える。逆数が非有限なら既存の除算kernelへ戻す。AVX2命令の削減だけでなく、追加の保守計算とBVH8への対照も含めた。

Core i7-13700KF / Clang 22.1.3 `-O2 -mavx2` / AVX2、3 scene×camera/random、各30 process pair。比は逆数/除算時間、区間はprocess ratio meanのbootstrap 95%。すべてのrayでbinary scalar、packet両方式、BVH8両方式のhit ID・距離・法線が一致し、軸平行rayとpacket端数1〜12も照合した。

| scene | ray class | packet inverse/divide | BVH8 inverse/divide |
|---|---|---:|---:|
| Cornell | camera | 1.583 [1.570, 1.609] | 1.015 [0.988, 1.024] |
| Cornell | random | 1.611 [1.605, 1.628] | 1.015 [0.996, 1.020] |
| 36灯 | camera | 1.428 [1.408, 1.451] | 0.997 [0.987, 1.021] |
| 36灯 | random | 1.202 [1.196, 1.220] | 0.999 [0.993, 1.007] |
| terrain | camera | 1.068 [1.050, 1.069] | 1.003 [0.996, 1.011] |
| terrain | random | 1.030 [1.023, 1.048] | 1.001 [0.973, 1.006] |

前回のAVX2 box maskは32-byte SIMD storeを16-byte `int[4]`へ書く幅不整合があったため、mask格納を`int64_t[4]`へ修正し、全測定を取り直した。修正版ではinverse packetは全6条件で遅く、比は1.030〜1.611（約3.0〜61.1%増、各95%区間も1より上）。laneごとに6つのt値と保守幅を計算する費用が、AVX2除算を除いた効果を上回った。既存BVH8のinverse/divideは全条件で区間が1を含み、差を判別できない。inverse packet / inverse BVH8の時間比は1.58〜2.24。全rayのhit ID・距離・normalは両packet kernelとBVH8の除算/逆数kernel間で一致した。追加の軸平行・端数1〜36・境界接触と1e-14のnear-grazing rayも照合した。乗算へ置き換えるときは、bound差の減算・逆数・乗算の丸めを包む幅が要り、単純な演算数比較では性能を予測できない。[全標本](measurements/bvh-ray-inverse.json)・[再現スクリプト](../tools/bench_bvh_ray_inverse.py)。terrain入力は既存のpacketベンチで生成してから同スクリプトを実行する。

## traversal終了laneへstreamの次rayを補充する

固定した4 rayずつを処理する方式では、1 rayのstackが空になっても同じ4本の最後のrayが終わるまでそのlaneは空く。stackが空いたlaneへ入力streamの次rayを入れ、処理を続けるrefill方式を測った。レイを事前sortせず、refillとhitの出力まで含む。同じAVX2 binary SAH BVH、Core i5-13600KF / MSVC Release、3 scene×camera/random、各30 process pair。

| scene | ray class | fixed lane fill | refill lane fill | refill/fixed時間比 [95%] |
|---|---|---:|---:|---:|
| Cornell | camera | 100.0% | 100.0% | 0.961 [0.950, 0.993] |
| Cornell | random | 58.7% | 100.0% | 0.861 [0.846, 0.874] |
| 36灯 | camera | 97.8% | 100.0% | 1.013 [0.997, 1.032] |
| 36灯 | random | 81.6% | 100.0% | 0.949 [0.930, 0.973] |
| terrain | camera | 86.6% | 100.0% | 0.925 [0.918, 0.943] |
| terrain | random | 68.3% | 100.0% | 0.804 [0.797, 0.819] |

paired-bootstrap 95%区間で、cameraの36灯以外は固定packetより速い。特にlane fillの低かったrandom streamで約5〜20%短縮し、空いたlaneを使う効果が見えた。refillはray順を処理途中でずらすため、cameraのCornellとterrainでも短縮したが、36灯cameraでは差を判別できない。lane fillだけから時間を予測できない。

それでもrefill/BVH8時間比は全条件で1.33〜1.85、全区間が1より上だった。binary tree内の空きlane再利用は固定packetより良い条件があるが、現行AVX2 BVH8の代替にはならない。全rayのhit ID・距離・normalを照合し、軸平行・near-grazing・端数1〜36 rayも検査した。intersection loop測定で、shading、sort、multi-threading、full renderは含まない。[全標本](measurements/bvh-ray-refill.json)・[再現スクリプト](../tools/bench_bvh_ray_refill.py)。terrain入力は既存packetベンチで生成してから実行する。

同じprobeでfinite any-hitも測った。seeded random originと下向き方向に最大距離 `0.05 + 3.95u` を与えた8192本の有限区間で、遮蔽率はCornell 29.8%、36灯52.6%、terrain52.6%。fixed lane fillは56.8/63.5/57.9%で、refillはいずれも約100%だった。refill/fixed時間比は0.746 [0.741,0.755]、0.740 [0.733,0.744]、0.717 [0.713,0.733]。refill/BVH8はCornell 0.949 [0.943,0.961]で約5%短い一方、36灯1.186 [1.183,1.199]、terrain1.134 [1.136,1.184]で遅かった。遮蔽が見つかるとstackを捨てて次rayへ進むany-hit semanticsを使い、遮蔽boolをscalar binaryとBVH8に照合した。

これは表面から実ライトへ飛ぶshadow rayのcaptureではなく、ランダム位置からの有限区間any-hit workloadである。CornellでのBVH8超えはこの限定ray分布だけの結果なので、実shadow streamとfull renderへの採用根拠にはしない。ray生成条件と全標本は同じ[測定JSON](measurements/bvh-ray-refill.json)に収録した。

## path tracingからcaptureした実shadow stream

人工rayではなく、既存のCPU `trace` が生成するsurface-to-area-light shadow rayをcaptureして比較した。captureはEmbree-enabled `rt_stream_sort` probeで2 spp、depth 6、power light selectionを使い、計測対象はそのray列をbinary SAH scalar、fixed 4-ray packet、lane-refill 4-ray packet、既存AVX2 BVH8で再生するintersection loop。blocked判定はscalar binaryとBVH8に一致した。

| scene | captured shadow rays | blocked | fixed fill | refill fill | refill/fixed時間比 [95%] |
|---|---:|---:|---:|---:|---:|
| Cornell | 約20,000 | 8.0〜8.4% | 97.2% | 100.0% | 1.097 [1.095, 1.128] |
| 36灯 | 約11,300 | 8.4〜9.1% | 74.7% | 100.0% | 0.956 [0.947, 0.967] |
| terrain | 約11,350 | 8.6〜8.9% | 58.5% | 100.0% | 0.769 [0.761, 0.785] |

6 seeds（123, 277, 419, 521, 613, 719）それぞれでcaptureし、各streamを10 process pair測定した。表はseedごとのratioを階層bootstrapした平均比の95%区間で、1未満がrefillの短縮を示す。seed別中央値の範囲はCornell 1.091〜1.145、36灯0.938〜0.966、terrain 0.756〜0.782。よってrefillは36灯で約4%、terrainで約23%固定packetより短く、lane fillが既に高いCornellでは約10%遅い傾向が6 seedsで一貫した。ただしrefill/BVH8時間比はCornell 1.677 [1.669,1.712]、36灯1.973 [1.948,1.980]、terrain1.674 [1.652,1.699]で全scene・全seedでBVH8が速い。4-ray binary packetへ組み込む既定機能にする根拠はなく、既存BVH8を代替する案でもない。

capture条件は2 spp・6 seeds、各scene 60 process pair。shadingやfull-renderの時間比ではない。再現はEmbree 4.5.0が見つかる環境で`tools/stream_sort`をRelease buildし、`tools/bench_bvh_shadow_refill.py`を実行する。スクリプトは各seedのray列を一度captureしてから再生を測る。[全標本とcapture件数](measurements/bvh-ray-shadow-refill.json)。

## 再現

Visual Studio x64 Developer Command PromptでRelease coreを用意してから:

```powershell
cl /nologo /O2 /MD /EHsc /std:c++17 /arch:AVX2 /Iinclude /Itools tools/bvh_ray_packet_probe.cpp build-x64/rtcore.lib /Fo:out/bvh_ray_packet_probe.obj /Fe:out/bvh_ray_packet_probe.exe
./.venv/Scripts/python.exe tools/bench_bvh_ray_packet.py
./.venv/Scripts/python.exe tools/bench_bvh_ray_fallback.py
./.venv/Scripts/python.exe tools/bench_bvh_ray_inverse.py
./.venv/Scripts/python.exe tools/bench_bvh_ray_refill.py
cmake -S tools/stream_sort -B out/stream_sort_build -DCMAKE_PREFIX_PATH=out/embree450 -DCMAKE_BUILD_TYPE=Release
cmake --build out/stream_sort_build --config Release --target rt_stream_sort
./.venv/Scripts/python.exe tools/bench_bvh_shadow_refill.py
```

probeはterrain入力を `out/ray-packet-terrain-384.rt` に生成し、30 paired processの全出力を [measurement JSON](measurements/bvh-ray-packet.json) に保存する。counting partition、gather、scatterまで同じmeasurementに含む。

## Axis-Normalized Ray-Box Intersection（固定box replay）

Friederichs et al. の方法（[Computer Graphics Forum, 2025](https://diglib.eg.org/items/b419b5a1-74b0-467d-8302-ea6878cb6f9d)）を probe に追加した。各rayで最も大きい絶対方向成分を選び、その成分を1、原点座標を0に正規化する。支配軸のslabはそのままパラメータ区間になり、残り2軸だけを割り算する。ray変換はrayごとに一度だけ行い、そのrayに対応する複数box判定で再利用する。

`axis-replay` はCornell sceneのbinary BVH node boundsから決定的に 16,384 rays × 32 boxes = 524,288 pairsを作る。既存 `Box::hit` と正規化方式に同じpair列を渡し、各pairのhit bool一致を測定前に検査する。Clang 22.1.3 Release `-O2 -mavx2` でprobeをビルドし、CPUはCore i7-13700KF。30 processを起動し、各process内で順序を交互にした13回の計測中央値を比較した。個々のpairはray全体からBVH nodeを決定的strideで選んだもので、実 traversal順ではない。

|方式 | 中央値 ms / 524,288 tests | scalar divide比 |
|---|---:|---:|
|既存3軸 `Box::hit` |46.49|1.000|
|Axis-normalized（ray変換費込み、32 boxへ再利用）|60.19|1.289|
|AVX2 4-ray/box divide mask（pair grouping済み）|19.22|0.412|
|AVX2 reciprocal mask（逆数作成・gather込み）|19.75|0.425|

scalar・axis-normalized・AVX2 divide・AVX2 reciprocalで hit mask は全 pair 一致し、hit数は163,097。正規化方式の計測にはrayごとの変換を含め、各replayで作った正規化rayをそのrayの32 box判定へ再利用した。正規化/3軸時間比中央値は1.289（process範囲1.246–1.333）で、この条件では28.9%遅い。AVX2 divide/scalar比中央値は0.412。reciprocal/divide packet比は1.033で、rayごとの逆数作成とpacket laneへのgatherも含めると約3.3%遅い。6 fixture（軸平行、接線上、ゼロ方向、subnormal方向）もroot boxで既存 `Box::hit` と一致した。論文が示すような「除算を6回から4回へ減らす」だけでは速度向上を予測できない。支配軸選択、ray変換、追加の区間clip、分岐と浮動小数点の特性が費用に加わる。AVX2 packet側はray/box pair groupingを測定前に用意しているため、groupingやデータ詰替え費は含まない。全方式ともisolated box kernelで、BVH traversal時間ではない。

このprobeはisolated box kernelであり、BVH8 traversal比較ではない。境界の正しさは固定pairと少数edge fixtureで確認したが、全てのparallel/subnormal/nonfinite入力やGPU実測の結論ではない。正規化方式はこのCPU条件では採用せず、packet方式もpair groupingを含むend-to-end費用は未測定。全process標本と再現script: [axis-normalized-box-replay.json](measurements/axis-normalized-box-replay.json)、`python tools/bench_axis_normalized_box.py`。

### many_lights BVH boundsでも固定box replay

同じray seed、pair数、kernelを `scenes/many_lights.rt` のbinary BVH node boundsへ適用した。16,384 rays × 32 boxes、524,288 pair、Core i7-13700KF / Clang 22.1.3 Release AVX2、30 process。box hit数は90,851で、scalar・axis-normalized・AVX2 divide・AVX2 reciprocalの全maskが一致した。

|方式|中央値 ms|scalar 3軸比|
|---|---:|---:|
|scalar 3軸|38.48|1.000|
|axis-normalized（変換費込み）|54.29|1.397|
|AVX2 4-lane divide mask|18.70|0.484|
|AVX2 reciprocal mask|18.66|0.485|

axis-normalized/scalar比のprocess範囲は1.338–1.496。Cornellの1.289より遅れが大きく、ray変換を32 boxへ再利用してもこの独立box workloadでは逆転しなかった。AVX2 packet比較では reciprocal が divide より約0.9%速い中央値だったが、この単回条件のpacket差を安定差とは主張しない。再現は `python tools/bench_axis_normalized_box.py scenes/many_lights.rt`、全process標本は [JSON](measurements/axis-normalized-box-replay-many_lights.json)。node bounds由来のpair replayであり、親子依存やearly pruningを含む実traversalではない。

### 実binary BVH traversalへ組み込む

fixed pair replayではray transformを32 boxに償却しても遅かったため、同じSAH binary BVH・同じhit処理のままbox predicateだけを置き換え、normalizationは各rayにつき一度、traversalの計時内で行うprobeも追加した。各rayのhit ID・距離・normalはscalar binaryとAVX2 BVH8の両方へ完全一致することを、測定前に照合した。30 process、各process内21回の順序交替測定から得た中央値。括弧内はprocess比のbootstrap median 95%区間。

|scene|ray class|rays|binary scalar ms|axis-normalized ms|BVH8 ms|axis / binary比 [95%]|
|---|---|---:|---:|---:|---:|---:|
|Cornell|camera|16,384|6.271|6.591|3.163|1.056 [1.047, 1.070]|
|Cornell|random|8,192|2.217|2.596|1.577|1.173 [1.160, 1.182]|
|many_lights|camera|16,384|9.476|10.142|4.522|1.087 [1.061, 1.095]|
|many_lights|random|8,192|6.630|7.409|3.446|1.122 [1.114, 1.135]|
|terrain_384|camera|16,384|43.571|46.033|22.846|1.052 [1.037, 1.065]|
|terrain_384|random|8,192|37.718|39.750|22.834|1.039 [1.030, 1.055]|

全6条件で区間が1を超え、axis-normalizedはbinary scalarより3.9〜17.3%遅かった。fixed pair replayより差が小さいのは、実BVH traversalではbox test回数が異なり、pruningと形状検査も含むためである。依然としてBVH8はこのsingle-ray probeでbinary scalarより速く、axis-normalizedはBVH8にも届かなかった。scene rendering全体、multi-threading、他CPUでは未測定。再現は `python tools/bench_axis_normalized_traversal.py`、実装と全90 process（camera/random各1行）の出力は [probe](../tools/bvh_ray_packet_probe.cpp) と [measurement JSON](measurements/axis-normalized-bvh-traversal.json)。
