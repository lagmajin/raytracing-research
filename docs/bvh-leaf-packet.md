# BVH leaf triangle packet probe

## Question

Can the existing four-lane triangle kernel help when candidates come from actual BVH leaves, rather than from a full triangle scan? This probe uses `Scene::build()` and its SAH `nodes` / `order` arrays, and changes no renderer code. It walks the scalar binary node tree with the same child push order as the production `Scene::intersect()` path. It compares that core query with a cached scalar leaf query and with packet4 testing of leaf-local triangles.

Only leaves whose entire primitive span consists of triangles are packetized. Mixed leaves use the scalar cached path in both probe variants; this preserves primitive order and avoids changing tie behavior between triangle and non-triangle tests. The existing kernel handles the four lane packet and scalar tail.

## Conditions and result

Windows x64, Core i5-13600KF, MSVC 19.51, Release `/O2`, AVX2. Scenes are Cornell room geometry plus a two-triangle-per-cell floor grid, side 16 (512 grid triangles) and side 32 (2048). Each query set contains 24,576 deterministic camera and diffuse-like rays. Each timing runs five traversals of that same set; nine process runs are summarized by median; the three timed modes are shuffled deterministically per process. The exact raw runs are in [bvh-leaf-packet.json](measurements/bvh-leaf-packet.json).

| Grid | BVH nodes / leaves | triangles per leaf histogram (0..4) | packet eligible leaves | lane use | core query ms | cached scalar ms | leaf packet4 ms | paired packet/scalar ratio (range) |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| 16 × 16 | 261 / 131 | 3, 0, 0, 0, 128 | 128 | 512 / 512 (100%) | 15.684 | 15.147 | 14.899 | 0.978 (0.892–0.993) |
| 32 × 32 | 1029 / 515 | 3, 0, 0, 0, 512 | 512 | 2048 / 2048 (100%) | 17.005 | 16.414 | 16.065 | 0.979 (0.945–1.127) |

The median of nine per-process paired packet/scalar ratios is 0.978 and 0.979 (about 2.2% faster), though individual ratios varied widely: 0.892–0.993 and 0.945–1.127. These are probe traversal timings only. Both alternatives are custom traversal code, so the core-query comparison is contextual, not a renderer speedup claim. Leaf pack construction (after the scene BVH and face cache were built) measured 0.064 ms and 0.208 ms median. Leaf face/packet vector capacity totals 110,592 B and 442,368 B respectively; this excludes the core BVH, vector objects, allocator metadata, and shared face cache.

All tested rays exactly matched `Scene::intersect()` for hit/miss, primitive ID, `t`, and normal in both variants. That is a per-query exact comparison, not a pixel image render test. The scene has only three mixed non-triangle leaves; their triangle candidate count is zero here. All grid triangles land in full four-triangle leaves, so this workload has no underfilled packet lanes. Other geometries and production scenes may have lower eligibility and utilization.

## Conclusion / limits

This establishes that feeding real SAH leaf contents to the existing packet kernel is feasible and exactly matched on these workloads. The measured gain is small after BVH traversal and dispatch overhead. There is no scene-level render benchmark, no packet integration into the production traversal, and no claim of production acceleration. Irregular and mixed primitive follow-up results are below. The next useful experiment would measure full render cost before considering a core change.

## Reproduction

From a VS 2026 x64 developer shell, run:

```powershell
pwsh -NoProfile -File tools/build_triangle_packet.ps1
pwsh -NoProfile -File tools/build_bvh_leaf_packet.ps1
.venv\Scripts\python.exe tools\bench_bvh_leaf_packet.py
.venv\Scripts\python.exe tools\bench_bvh_leaf_packet_mixed.py
```

The benchmark script generates both scenes, runs nine separate processes per scene with shuffled mode order, verifies stable correctness and workload fields, and rewrites the JSON results. `leaf_build_ms` measures leaf-local face/packet preparation after `Scene::build()` has completed; it excludes Scene BVH and shared face cache construction. The probe links `out/triangle_packet_kernel.obj` from the existing triangle packet experiment and `build-x64/rtcore.lib`. Invoke it with a scene path, for example:

```powershell
out/bvh_leaf_packet_probe.exe out/leaf-grid-16.rt
```

## Irregular and mixed leaf follow-up

To test the earlier all-full-leaf limitation, six additional scenes were generated from Cornell geometry plus 320 seeded irregular triangles. The mixed group also adds 160 spheres and 160 quads, distributed through the same region. Each seed gets 9 separate process runs with timed method order shuffled; each process keeps the same deterministic 24,576 ray set and exact query checks. Full rows are in [bvh-leaf-packet-mixed.json](measurements/bvh-leaf-packet-mixed.json).

| Scene / seed | triangle leaf histogram (0..4) | eligible leaves | triangle candidate coverage | lane utilization | paired packet/scalar median (range) |
|---|---|---:|---:|---:|---:|
| irregular 11 | 3, 0, 24, 44, 35 | 103 | 100% | 77.7% | 0.981 (0.968–1.006) |
| irregular 23 | 3, 2, 26, 46, 32 | 106 | 100% | 75.5% | 0.979 (0.959–1.034) |
| irregular 37 | 3, 0, 31, 46, 30 | 107 | 100% | 74.8% | 0.985 (0.963–1.087) |
| mixed 11 | 32, 76, 68, 28, 6 | 30 | 26.6% | 70.8% | 1.001 (0.997–1.092) |
| mixed 23 | 36, 81, 71, 27, 4 | 28 | 24.7% | 70.5% | 1.007 (0.978–1.122) |
| mixed 37 | 39, 75, 64, 31, 6 | 28 | 24.7% | 70.5% | 0.989 (0.870–1.027) |

Irregular triangles preserve full candidate coverage even though 22–25% of SIMD slots are unused. Their packet/scalar medians show roughly 1.5–2.1% lower query time, but process ranges cross 1.0 and include large outliers. Mixed scenes expose the practical limit: only about one quarter of triangle candidates reside in leaves consisting entirely of triangles, and paired ratios center near parity with wide noise. All six scenes exactly match the existing core hit ID, `t`, and normal. This evidence is not strong enough to recommend production integration; mixed eligibility and noisy sub-2% gains make the change a no-go absent a full-render benefit.

Reproduce the follow-up after the same two build commands above with:

```powershell
.venv\Scripts\python.exe tools\bench_bvh_leaf_packet_mixed.py
```
