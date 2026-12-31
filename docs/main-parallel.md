# Main CPU BVH and deeper GPU shadow queries

## Algorithms and controls

The CPU binary builder partitions the existing primitive order before launching the right subtree asynchronously. Left and right touch disjoint order intervals, with private bin and sweep scratch, statistics and node buffers. After joining, relocate right child indices to preserve serial preorder. Maximum eight workers, split threshold 32768 primitives. Geometry cache builds stay serial to avoid cloning or sharing mutable scratch. Source data and GPU BLAS are unchanged. This is independent of [the previous miniature auxiliary builder](aux-mini.md).

The CPU shadow study follows [Embree any-hit traversal](https://github.com/RenderKit/embree/blob/cee974a7c2b7d281c00165ecfc530f3dde4405e6/kernels/bvh/bvh_traverser1.h#L435-L465) (Apache-2.0), implemented independently. Enumerate nonzero group and leaf masks in ascending bit order. The additional prefetch variant hints the next surviving primitive in the current group. Dense masks and early hits may waste this work. Box tests remain unchanged.

For DXR and Vulkan, deeper uses the existing FP32 positive blocker witness beyond the first bounce as well. A miss always falls through to the original visibility query. Only the fixed opaque 64-triangle auxiliary tree is used. Eligibility and finite precision limitations are as in [the fixed controls](aux-frames.md). More hardware queries avoided need not imply lower time.

## Measurements

Windows Release, i7-13700KF, RTX 4070 Ti 621.47, static standard 1920x1080 scenes (Junkshop normal.rt), depth 3, seed 42 where supported. 12 workers for 1 spp CPU rendering. GPU 2 spp. Rebuild rtcore, rt_render, rt_dxr and rt_nri_vk_gbuffer_probe in the same directories as [the previous experiment](aux-mini.md).

    python experiments/renderer-performance/build_aux_frames.py
    $env:AUX_BUILDERS='4'
    python experiments/renderer-performance/bench_aux_frames.py out/interiors/kitchen/kitchen.rt out/classroom/room.rt out/interiors/studio/normal.rt
    python experiments/renderer-performance/audit_aux_depth.py out/interiors/kitchen/kitchen.rt out/classroom/room.rt out/interiors/studio/normal.rt

Two runs per mode in forward and reverse order. CPU render_ms measures one render. GPU uses six identical samples of the same view in one resident submission, resetting queues, with one warmup and the median of five GPU timestamp intervals, averaged across runs. No per-frame image transfers. Wall seconds include the entire process, including six frames on GPU. Separate single-frame native output checked against the first GPU resident native result. Quality compares linear RGB PFM values against the first native output of that API and scene, not a high-spp ground truth. Never compare raw CPU and GPU frame times as equal work.

Order in each CPU cell follows tools/render.py --shadow-aux native / parallel / fixed / bits / prefetch / parallel_scan. The first two disable auxiliary shadows. The last combines parallel main construction with auxiliary bit scanning and prefetch. GPU order is native / fixed / deeper.

CPU build is binary tree time before packing. GPU build column is CPU-side auxiliary construction only. Zero indicates no auxiliary tree. Host memory is the observed peak process working set and GPU memory the local usage at measurement markers, with no transient VRAM peak claim. [Raw data](measurements/main-parallel.csv) includes hardware AS times (as_ms), auxiliary build times and cumulative scratch capacity (not simultaneous peak) in addition to process measurements.

| API | Scene | Render ms | Build ms | Wall s | MiB |
|---|---|---|---|---|---|
| dxr | Kitchen | 20.54 / 21.74 / 22.69 | 0.00 / 15.72 / 18.97 | 1.95 / 1.96 / 2.23 | 980.90 / 980.90 / 980.90 |
| dxr | Classroom | 22.93 / 22.18 / 23.51 | 0.00 / 8.40 / 9.87 | 1.77 / 1.68 / 1.93 | 429.34 / 429.34 / 429.34 |
| dxr | Junkshop | 20.62 / 20.37 / 20.47 | 0.00 / 42.99 / 42.51 | 4.83 / 4.98 / 4.92 | 1627.59 / 1627.59 / 1627.59 |
| vulkan | Kitchen | 44.14 / 43.47 / 42.13 | 0.00 / 15.04 / 16.09 | 6.89 / 6.77 / 6.69 | 651.61 / 651.61 / 651.61 |
| vulkan | Classroom | 24.75 / 25.72 / 25.09 | 0.00 / 7.95 / 7.63 | 4.71 / 4.99 / 4.88 | 578.86 / 578.86 / 578.86 |
| vulkan | Junkshop | 75.13 / 75.32 / 75.51 | 0.00 / 42.71 / 47.43 | 15.12 / 15.31 / 15.52 | 804.29 / 804.29 / 804.29 |
| cpu | Kitchen | 7423.39 / 7436.94 / 7490.55 / 7432.18 / 7353.68 / 7375.22 | 1932.94 / 488.60 / 1923.15 / 1960.01 / 1933.43 / 482.45 | 10.48 / 9.02 / 10.52 / 10.50 / 10.40 / 8.99 | 796.25 / 799.18 / 796.33 / 796.28 / 796.35 / 798.94 |
| cpu | Classroom | 9084.69 / 9040.28 / 9584.67 / 9463.26 / 9363.60 / 9412.90 | 785.87 / 209.97 / 797.22 / 891.04 / 797.11 / 197.81 | 12.40 / 11.78 / 12.99 / 13.08 / 12.74 / 12.18 | 209.52 / 210.21 / 209.88 / 209.52 / 209.50 / 210.78 |
| cpu | Junkshop | 2995.84 / 3048.77 / 3026.11 / 3029.53 / 3004.14 / 3061.03 | 4724.50 / 1178.03 / 4717.81 / 4662.31 / 4773.33 / 1192.78 | 10.74 / 7.27 / 10.87 / 10.76 / 10.84 / 7.34 | 3436.67 / 3436.68 / 3436.68 / 3436.65 / 3436.67 / 3436.67 |

Standalone main_parallel_test.cpp linked with Release rtcore compared 140000 synthetic triangles. Serial and parallel median, SAH and sparse SAH with sweep produced identical primitive order, child indices, ranges and bounds across 83391, 95675 and 95401 nodes respectively. The sub1 radiance interpolation update af717442 is unrelated to these tests.

## Shadow audit and adoption

[Separate diagnostic draws](measurements/main-shadow.csv) accumulate tested segments, positive witnesses and positive witnesses contradicted by native visibility in RGB. Each audit uses one 2 spp image. Every positive witness is checked against native visibility. The diagnostic intentionally suppresses other lighting output, so its execution time is excluded. Hits count visibility calls avoidable in the corresponding beauty path, not hardware node tests.

| Backend | Scene | First-bounce witnesses | All-bounce witnesses | Eligible across all bounces | Contradictions |
|---|---|---:|---:|---:|---:|
| DXR | Kitchen | 344776 | 1230576 | 5224514 | 0 |
| Vulkan | Kitchen | 344909 | 1230671 | 5224934 | 0 |
| DXR | Classroom | 25047 | 71381 | 6661504 | 0 |
| Vulkan | Classroom | 25047 | 71381 | 6661502 | 0 |
| Both | Junkshop | 0 | 0 | 0 | 0 |

The 72 timed outputs matched their respective native linear images with RMSE and maximum absolute difference zero. All six resident baseline images also matched separate one-shot draws. No claim is made about arbitrary grazing rays. No eligible shadow rays occurred in standard Junkshop normal.rt.

Enable parallel construction by default for ordinary CPU offline renders through tools/render.py. Use --serial-bvh to force serial. Direct native invocations can opt in via RT_MAIN_PARALLEL=1. This reduced CPU binary build time by 73 to 75 percent and process wall time in both repetitions on all three inputs. Temporary right-subtree storage increases memory pressure. Kitchen peak working set grew by about 3 MiB. The sum of branch capacities is not an estimate of peak live storage. Keep mask and prefetch experiments optional. Prefetch helped relative to fixed auxiliary traversal but failed to consistently beat native. Deeper shadow tests saved 23.6 percent of eligible visibility calls in Kitchen and 1.1 percent in Classroom. The additional software tests regressed DXR Kitchen, and the Vulkan Kitchen improvement did not generalize to Classroom. Retain the opt-in GPU route. No scene-specific switches. Two runs per mode cannot establish tail latency.
