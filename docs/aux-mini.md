# Parallel auxiliary subtrees and pilot-ranked shadow candidates

This is an independent, fixed-fanout adaptation of [bvh v2 MiniTreeBuilder](https://github.com/madmann91/bvh/blob/ad9f7ee3fa54014cef8e789a8d45a3c2e7a117d0/src/bvh/v2/mini_tree_builder.h) (MIT). It affects only the optional opaque shadow BVH8. CPU builds the list and bounds for all backends. The primary tree and vendor acceleration structures are unchanged.

## Methods

In tools/render.py use --shadow-aux with one of these names. The following is also the table order.

1. native uses ordinary traversal.
2. fixed uses the previous top-64 triangle-area selection with centroid splits and serial bounds.
3. mini processes contiguous input ranges with at most eight asynchronous local heaps for scenes with at least 4096 primitives. It merges these in range order, partitions the result spatially and constructs eight miniature eight-leaf bounds nodes concurrently before completing their root. Unlike open-ended MiniTreeBuilder, no upper treelet is expanded and there is no grid of arbitrary-sized trees. Local top K is sufficient for global top K by area, with potentially different IDs at equal areas.
4. auto_split chooses 0 through 8 duplicate references by comparing projected box waste of high-waste candidates with displaced triangle area. This is a heuristic. It uses [longest-edge reference splitting](aux-split.md).
5. success ranks up to 128 area candidates by empirical hit fraction on up to 256 deterministic primitive-center to emitter-center segments. Each candidate sees the same denominator. An intersection anywhere strictly inside the segment is a positive observation, even behind another candidate. Total pilot_hits counts all such pairs, not unique occluded rays. This is a geometric pilot, not per-frame GPU feedback. No emitter leaves the area ranking intact.
6. adaptive combines mini, success and auto_split. It keeps the highest success ranks before choosing which retained bounds to split.

All tests preserve the native fallback and original witness positions. Synthetic checks include zero and three splits, deterministic repeated builds on 4096 primitives and the prior containment tests. Build the test with C++17 and link the Release rtcore library for Primitive::center.

## Reproduction

Build as in [the fixed-capacity study](aux-builders.md), including its shader variants. Use PowerShell at the repository root.

    $env:AUX_BUILDERS='3'
    python experiments/renderer-performance/bench_aux_frames.py out/interiors/kitchen/kitchen.rt out/classroom/room.rt out/interiors/studio/normal.rt

Windows Release, i7-13700KF, RTX 4070 Ti driver 621.47. Static standard offline scenes including Junkshop normal.rt. Full HD, depth 3, 12 CPU workers at 1 spp, GPUs at 2 spp, seed 42 where supported. Two process starts per mode in forward and reverse order. Initial GPU attempts with the Studio-only setting did not yield frame timestamps and are excluded. A Vulkan executable was relinked after the earlier process exited. The first CPU Kitchen series overlapped compilation. All twelve Kitchen CPU runs were repeated after GPU testing. The earlier series is retained as included=0. A first DXR replay returned zero timestamps with stale indirect queue state. Both APIs now reset queue counters before each repeated draw. Only corrected GPU runs are included.

RT_AUX_REPEAT repeats the identical standard global sample indices six times in one GPU submission with resident pipelines and acceleration structures. No Studio history bits and no intermediate image readback. The first timestamp interval warms up. GPU time is the mean of the two within-run medians of the next five intervals. The timestamps cover the path and resolve loop, excluding final export, setup and host waits. Quality uses only the final linear PFM per process against that API and scene's first native run. This is not a moving camera, high-spp reference or interactive presentation test. CPU uses render_ms. Do not compare CPU and GPU times directly.

[Raw records](measurements/aux-mini.csv) include per-frame intervals, process wall seconds, build milliseconds and memory in bytes. Build includes candidate selection, pilot, partition and serialization of the auxiliary structure, excluding hardware AS build. Memory ranges show observed CPU process peak working set or GPU local usage at markers, not transient GPU peaks. Build excludes native. Splits show auto_split / adaptive. Hits show success / adaptive.

| API | Scene | Render ms | Build ms | Splits | Pilot hits | MiB |
|---|---|---|---|---|---|---|
| cpu | Kitchen | 7410.11 / 7341.77 / 7404.49 / 7347.73 / 7328.26 / 7351.70 | 18.10 / 5.32 / 16.07 / 16.18 / 5.96 | 8.00 / 8.00 | 103.00 / 103.00 | 796.0-797.2 |
| cpu | Classroom | 8399.27 / 8563.42 / 9450.92 / 9320.06 / 9313.83 / 9287.75 | 7.36 / 3.28 / 7.63 / 8.11 / 3.36 | 8.00 / 8.00 | 2.00 / 2.00 | 209.2-210.9 |
| cpu | Junkshop | 2914.89 / 2918.01 / 2929.27 / 2917.70 / 2924.66 / 2920.02 | 38.42 / 12.39 / 39.03 / 44.23 / 12.26 | 8.00 / 8.00 | 0.00 / 0.00 | 3436.6-3436.7 |
| dxr | Kitchen | 20.49 / 20.71 / 20.44 / 21.14 / 20.51 / 20.70 | 16.92 / 4.92 / 18.39 / 19.44 / 5.54 | 8.00 / 8.00 | 103.00 / 103.00 | 980.9-980.9 |
| dxr | Classroom | 21.95 / 21.50 / 22.28 / 21.40 / 21.65 / 21.24 | 8.37 / 3.31 / 9.45 / 9.27 / 3.93 | 8.00 / 8.00 | 2.00 / 2.00 | 429.3-429.3 |
| dxr | Junkshop | 20.23 / 20.04 / 19.95 / 20.22 / 20.15 / 20.15 | 43.02 / 12.19 / 43.57 / 39.72 / 12.43 | 8.00 / 8.00 | 0.00 / 0.00 | 1627.6-1627.6 |
| vulkan | Kitchen | 41.32 / 43.46 / 41.84 / 42.06 / 42.21 / 42.31 | 21.27 / 5.62 / 18.08 / 18.79 / 5.75 | 8.00 / 8.00 | 103.00 / 103.00 | 651.6-651.6 |
| vulkan | Classroom | 24.34 / 26.17 / 24.28 / 24.01 / 30.22 / 24.24 | 7.44 / 3.34 / 7.71 / 8.99 / 3.99 | 8.00 / 8.00 | 2.00 / 2.00 | 578.9-578.9 |
| vulkan | Junkshop | 74.44 / 74.45 / 74.55 / 73.98 / 74.53 / 73.88 | 47.46 / 13.16 / 42.78 / 43.26 / 13.53 | 8.00 / 8.00 | 0.00 / 0.00 | 804.3-804.3 |

Reference check at start showed sub1 af717442 (radiance interpolation, outside this test) and issue heads #138 and sub1 #22.

## Adoption

All 108 included final images matched the per-backend baseline exactly (linear RGB RMSE and peak difference zero). Each GPU baseline replay was also compared against a separate one-shot native output. This is finite evidence for static views and identical random indices only. No intermediate frames were read back.

Use mini for parallel construction when an auxiliary tree is requested and build latency matters. Keep the serial fixed control for comparisons. The regular renderer remains on native traversal. No per-device or per-scene rules were introduced. Building a tree quickly does not imply faster resident traversal. All three real scenes saturated the eight-split budget. The pilot had little signal on Classroom and no eligible emitter segments in Junkshop normal.rt. Neither adaptive splitting nor pilot selection has demonstrated a general advantage. Two processes per mode are insufficient for tail-latency conclusions.
