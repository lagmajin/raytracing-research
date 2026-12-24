# BVH leaf triangle packet probe

## Question

Can the existing four-lane triangle kernel help when candidates come from actual BVH leaves, rather than from a full triangle scan? This probe uses `Scene::build()` and its SAH `nodes` / `order` arrays, and changes no renderer code. It walks the scalar binary node tree with the same child push order as the production `Scene::intersect()` path. It compares that core query with a cached scalar leaf query and with packet4 testing of leaf-local triangles.

Only leaves whose entire primitive span consists of triangles are packetized. Mixed leaves use the scalar cached path in both probe variants; this preserves primitive order and avoids changing tie behavior between triangle and non-triangle tests. The existing kernel handles the four lane packet and scalar tail.

## Conditions and result

Windows x64, Core i5-13600KF, MSVC 19.51, Release `/O2`, AVX2. Scenes are Cornell room geometry plus a two-triangle-per-cell floor grid, side 16 (512 grid triangles) and side 32 (2048). Each query set contains 24,576 deterministic camera and diffuse-like rays. Each timing runs five traversals of that same set; nine process runs are summarized by median; the three timed modes are shuffled deterministically per process. The exact raw runs are in [bvh-leaf-packet.json](measurements/bvh-leaf-packet.json).

| Grid | BVH nodes / leaves | triangles per leaf histogram (0..4) | packet eligible leaves | lane use | core query ms | cached scalar ms | leaf packet4 ms | paired packet/scalar ratio (range) |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| 16 × 16 | 261 / 131 | 3, 0, 0, 0, 128 | 128 | 512 / 512 (100%) | 15.676 | 15.079 | 14.755 | 0.987 (0.972–1.023) |
| 32 × 32 | 1029 / 515 | 3, 0, 0, 0, 512 | 512 | 2048 / 2048 (100%) | 16.999 | 16.276 | 16.030 | 0.985 (0.969–1.002) |

The median of nine per-process paired packet/scalar ratios is 0.987 and 0.985 (about 1.3% and 1.5% faster). Individual ratios ranged from 0.972–1.023 and 0.969–1.002. These are probe traversal timings only. Both alternatives are custom traversal code, so the core-query comparison is contextual, not a renderer speedup claim. Leaf pack construction (after the scene BVH and face cache were built) measured 0.064 ms and 0.280 ms median. Leaf face/packet vector capacity totals 110,592 B and 442,368 B respectively; this excludes the core BVH, vector objects, allocator metadata, and shared face cache.

All tested rays exactly matched `Scene::intersect()` for hit/miss, primitive ID, `t`, and normal in both variants. That is a per-query exact comparison, not a pixel image render test. The scene has only three mixed non-triangle leaves; their triangle candidate count is zero here. All grid triangles land in full four-triangle leaves, so this workload has no underfilled packet lanes. Other geometries and production scenes may have lower eligibility and utilization.

## Conclusion / limits

This establishes that feeding real SAH leaf contents to the existing packet kernel is feasible and exactly matched on these workloads. The measured gain is small after BVH traversal and dispatch overhead. There is no scene-level render benchmark, no packet integration into the production traversal, and no claim of production acceleration. The next useful experiment would sweep irregular / mixed triangle meshes, report packet-eligible candidate coverage and lane fill, and measure full render cost before considering a core change.

## Reproduction

From a VS 2026 x64 developer shell, run:

```powershell
pwsh -NoProfile -File tools/build_triangle_packet.ps1
pwsh -NoProfile -File tools/build_bvh_leaf_packet.ps1
.venv\Scripts\python.exe tools\bench_bvh_leaf_packet.py
```

The benchmark script generates both scenes, runs nine separate processes per scene with shuffled mode order, verifies stable correctness and workload fields, and rewrites the JSON results. `leaf_build_ms` measures leaf-local face/packet preparation after `Scene::build()` has completed; it excludes Scene BVH and shared face cache construction. The probe links `out/triangle_packet_kernel.obj` from the existing triangle packet experiment and `build-x64/rtcore.lib`. Invoke it with a scene path, for example:

```powershell
out/bvh_leaf_packet_probe.exe out/leaf-grid-16.rt
```

The benchmark script generates `out/leaf-grid-16.rt` and `out/leaf-grid-32.rt`, runs nine separate processes per scene with shuffled mode order, verifies stable correctness/workload fields, and rewrites the JSON results. `leaf_build_ms` measures leaf-local face/packet preparation after `Scene::build()` has completed; it excludes Scene BVH and shared face cache construction.
