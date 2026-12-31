# Fixed-capacity auxiliary BVH8 builders

Independent implementation inspired by [cuBQL local Morton rebinning](https://github.com/NVIDIA/cuBQL/blob/02890f880bf2dadbcd91c4950ff4da1998a79c52/cuBQL/builder/cuda/rebinMortonBuilder.h) (Apache-2.0) and [bvh v1 locally ordered clustering](https://github.com/madmann91/bvh/blob/2fd0db62022993963a7343669275647cb073e19a/include/bvh/locally_ordered_clustering_builder.hpp) (MIT). The CPU builds all three backend layouts. GPU traversal uses the same fixed shader binary for each auxiliary layout. These options change only the ordering of 64 candidate triangles in the [existing shadow accelerator](aux-frames.md). They do not replace primary BVHs or driver BLAS.

- Native disables the auxiliary tree. Fixed uses recursive longest centroid-axis median splits.
- Morton sorts 10 bits per centroid coordinate and recomputes keys in the local centroid box of each tied run. Unsplittable runs retain stable order. The synthetic multiscale test exercised eight rebin operations and checked exact order. Coincident centers terminate deterministically.
- PLOC starts with this Morton order. Equal-size clusters choose minimum joint box surface area in a radius of eight slots. Mutual pairs merge until each round has doubled cluster size, up to eight triangles. Isolated survivors pair in order. This fixed-width restriction keeps the GPU layout unchanged and differs from unrestricted PLOC.

## Measurement

Build the Release binaries and shaders as in [the previous study](aux-frames.md). Run in PowerShell from the repository root.

    $env:AUX_BUILDERS='1'
    python experiments/renderer-performance/bench_aux_frames.py out/interiors/kitchen/kitchen.rt out/classroom/room.rt out/interiors/studio/normal.rt

For manual use, tools/render.py accepts --shadow-aux morton or --shadow-aux ploc on the standard offline Production path. Windows, i7-13700KF (12 workers), RTX 4070 Ti 621.47. Static 1920x1080, depth 3, 1 spp CPU and 2 spp GPU, seed 42 where supported. Vulkan uses its native sequence. Standard Junkshop normal.rt, no scene-specific overrides. Two separate process runs per mode, forward then reverse. Compare modes within each API only. These are offline timings including a separate wall measurement, not a resident viewport benchmark.

[Raw results](measurements/aux-builders.csv). Render and wall columns list native / fixed / Morton / PLOC means. Build and layout omit native. Build includes scanning the scene, selection, ordering and serialization of the auxiliary BVH only. Layout measures ordering alone. Render is render_ms (CPU), gpu_dispatch_ms (DXR), workload_ms (Vulkan). Wall seconds include process startup through exit. Memory range across modes is sampled process peak working set for CPU and maximum reported local usage at instrumented markers for GPU, not continuous VRAM peaks. Raw host and local are bytes. Rebins count locally re-encoded ranges.

| API | Scene | Render ms | Build ms | Layout us | Wall s | MiB | Rebins |
|---|---|---|---|---|---|---|---|
| dxr | Kitchen | 22.58 / 21.55 / 22.47 / 22.24 | 17.35 / 15.31 / 18.64 | 19.30 / 12.20 / 94.10 | 2.14 / 2.09 / 2.11 / 2.22 | 980.9-980.9 | 0 |
| dxr | Classroom | 22.08 / 22.26 / 24.30 / 21.99 | 8.69 / 7.89 / 8.14 | 18.00 / 12.05 / 58.30 | 1.58 / 1.60 / 1.67 / 1.62 | 429.3-429.3 | 0 |
| dxr | Junkshop | 21.00 / 21.04 / 20.60 / 20.81 | 38.59 / 46.05 / 46.33 | 13.95 / 13.40 / 63.55 | 5.02 / 4.82 / 4.93 / 5.02 | 1627.6-1627.6 | 0 |
| vulkan | Kitchen | 164.04 / 144.89 / 164.71 / 177.18 | 14.28 / 14.76 / 14.82 | 20.70 / 23.15 / 67.00 | 6.67 / 6.81 / 6.88 / 6.74 | 651.6-651.6 | 0 |
| vulkan | Classroom | 101.27 / 63.69 / 72.26 / 63.66 | 7.05 / 7.05 / 7.37 | 16.45 / 15.90 / 73.65 | 4.48 / 4.37 / 4.36 / 4.61 | 578.9-578.9 | 0 |
| vulkan | Junkshop | 316.25 / 324.03 / 328.43 / 354.68 | 40.07 / 41.05 / 44.31 | 328.05 / 251.95 / 65.00 | 15.24 / 15.09 / 15.35 / 15.56 | 804.3-804.3 | 0 |
| cpu | Kitchen | 6809.12 / 6880.35 / 6904.87 / 6841.65 | 13.74 / 14.14 / 14.26 | 23.90 / 19.70 / 65.60 | 10.35 / 9.97 / 9.92 / 9.82 | 796.1-796.3 | 0 |
| cpu | Classroom | 9188.73 / 9247.90 / 8855.02 / 9305.76 | 7.21 / 7.20 / 6.89 | 24.05 / 17.90 / 53.60 | 12.60 / 12.59 / 12.26 / 12.61 | 209.2-209.5 | 0 |
| cpu | Junkshop | 2870.32 / 2787.01 / 2953.48 / 2974.11 | 36.57 / 36.22 / 35.67 | 23.65 / 21.50 / 60.60 | 10.53 / 10.58 / 10.92 / 10.90 | 3436.6-3436.7 | 0 |

The fixed, Morton and PLOC payloads are all 4292 bytes on CPU and 4036 bytes before GPU packing. Temporary sort and clustering storage is host-side. A zero linear RGB peak difference against the first native PFM in a backend/scene pair is finite test evidence only. There is no independent high-spp reference. The sub1 main update af717442 concerns radiance interpolation and does not change this builder comparison.

## Decision

All 72 linear images matched their backend and scene baseline (maximum absolute difference and RMSE zero). No selected real-scene run required Morton rebinning. Results therefore measure Morton order and clustering, with local rebinning exercised separately on synthetic data.

Keep both options experimental. The DXR Junkshop Morton mean saves about 0.4 ms over native, but the winner flips with order. Even if maintained, approximately 115 frames would be needed to amortize 46 ms of construction alone, ignoring upload. Ordering accounts for only about 13 microseconds of this build. Vulkan Classroom native swings from 62.59 to 139.94 ms. Fixed and PLOC are nearly tied there. Kitchen Vulkan fixed beats both new layouts. CPU Classroom Morton loses in the first round and wins in the second. Avoid per-scene defaults or claims of significance from two samples. Investigate candidate selection during existing geometry processing before reducing sorting cost further.
