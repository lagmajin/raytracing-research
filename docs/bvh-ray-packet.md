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

## 再現

Visual Studio x64 Developer Command PromptでRelease coreを用意してから:

```powershell
cl /nologo /O2 /MD /EHsc /std:c++17 /arch:AVX2 /Iinclude /Itools tools/bvh_ray_packet_probe.cpp build-x64/rtcore.lib /Fo:out/bvh_ray_packet_probe.obj /Fe:out/bvh_ray_packet_probe.exe
./.venv/Scripts/python.exe tools/bench_bvh_ray_packet.py
./.venv/Scripts/python.exe tools/bench_bvh_ray_fallback.py
```

probeはterrain入力を `out/ray-packet-terrain-384.rt` に生成し、30 paired processの全出力を [measurement JSON](measurements/bvh-ray-packet.json) に保存する。counting partition、gather、scatterまで同じmeasurementに含む。
