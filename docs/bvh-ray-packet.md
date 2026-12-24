# 4 ray × 1 node のAVX2 traversal probe

既存AVX2 BVH8は1 rayで8 child boundsを同時判定する。別案として、4 ray laneがそれぞれ現在位置のbinary BVH nodeを持ち、4個の異なるnode boundsをgatherしてAVX2で判定するprobeを追加した。laneごとのstackとclosest distanceを持ち、leaf primitive testは既存Sceneと同じ交差関数を使う。BVH構築・primitive配列・レイは同一で、single-ray binary traversalと既存BVH8 traversalの双方にhit ID・距離・法線を完全照合する。

## 条件

Core i5-13600KF / Visual Studio 2026 Release、MSVC x64、AVX2 double、単一thread。Cornell、36灯scene、294,912 triangleの波状terrain+36灯を使い、各sceneで16,384 camera ray（64²×4 sample）と8,192 seeded random rayを別々に処理した。30 process pair、process内は各方式5 traversalを7回交互順で測定し、その7回平均をprocess値にした。比はpacket4 / 対象方式。1未満がpacket4の短縮。95%区間は30 paired ratio meanの50,000回bootstrap。

| scene | ray class | active node-lane fill | binary scalar ms | 4-ray packet ms | BVH8 ms | packet / binary [95%] | packet / BVH8 [95%] |
|---|---|---:|---:|---:|---:|---:|---:|
| Cornell | camera | 100.0% | 7.950 | 6.270 | 4.043 | 0.782 [0.769, 0.807] | 1.500 [1.476, 1.598] |
| Cornell | random | 58.7% | 3.037 | 3.252 | 2.235 | 1.077 [1.068, 1.107] | 1.470 [1.447, 1.505] |
| 36灯 | camera | 97.8% | 11.530 | 8.913 | 5.597 | 0.763 [0.765, 0.809] | 1.575 [1.551, 1.627] |
| 36灯 | random | 81.6% | 8.565 | 8.907 | 4.702 | 1.035 [1.013, 1.064] | 1.879 [1.845, 1.935] |
| terrain | camera | 86.6% | 83.396 | 79.516 | 45.246 | 0.941 [0.931, 0.960] | 1.722 [1.690, 1.757] |
| terrain | random | 68.3% | 82.466 | 85.486 | 49.867 | 1.027 [1.012, 1.045] | 1.666 [1.645, 1.700] |

active node-lane fillはnode処理roundごとの有効ray lane数を4 lane slotsで割った値。camera rayは近いsampleを隣接laneへ置くためfillが86.6〜100%で、packet4はbinary scalarより6〜24%短かった。一方、4-ray kernelは異なるnodeのbounds gather、rayごとのstack維持、BVH8で行う2段collapseの欠如を含み、既存BVH8より全条件で50〜88%長かった。random raysはpacket4がbinary scalarより2.7〜7.7%遅く、fillも58.7〜81.6%に留まる。lane fillが高いことだけではAVX2 BVH8を超える根拠にならない。

各processで全generated rayのhit ID・距離・normalがbinary scalar、4-ray packet、BVH8の三方式で完全一致した。さらにroot AABBの軸parallel rayとpacket端数1〜12 rayを照合した。全てのbenchmark ray groupは4の倍数なので、表のnode-lane fillは階層内のlane activityを示し、stream tailのpaddingは表していない。

このprobeはAVX2 across raysの成立性確認で、実renderのray gather/sort/scatter、material shading、shadow any-hit、multi-threadingは含まない。binary scalarへの短縮も描画時間への短縮ではない。現状では実装候補のまま保留し、次に調べる価値があれば既存BVH8形式のままray laneをまとめるか、必要なsource grouping費を含む比較へ進む。

## 再現

Visual Studio x64 Developer Command PromptでRelease coreを用意してから:

```powershell
cl /nologo /O2 /MD /EHsc /std:c++17 /arch:AVX2 /Iinclude /Itools tools/bvh_ray_packet_probe.cpp build-x64/rtcore.lib /Fe:out/bvh_ray_packet_probe.exe
./.venv/Scripts/python.exe tools/bench_bvh_ray_packet.py
```

probeはterrain入力を `out/ray-packet-terrain-384.rt` に生成し、30 paired processの全出力を [measurement JSON](measurements/bvh-ray-packet.json) に保存する。
