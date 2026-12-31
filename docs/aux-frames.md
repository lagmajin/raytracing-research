# Shadow BVH8 on three offline production inputs

This is an independent adaptation of [TinyBVH](https://github.com/jbikker/tinybvh/tree/58439efd892f6738f7ffc4e7fcf3cd50ecb9a3b2/examples) (MIT, optimizer and DOBB examples). The auxiliary structure keeps 64 large diffuse triangles including split quads. The two-level layout fixes eight children per node. Reinsertion is restricted to paired leaf subtrees, swapping across groups to lower combined parent surface area. It cannot move arbitrary internal subtrees. DOBB minimizes summed child area per node over identity and three 45-degree coordinate rotations. This small frame set avoids per-child ray transforms. No native acceleration structure is rewritten.

Only a positive world-space primitive test can terminate an any-hit query. Failed candidates, missing trees, opacity maps and insufficient face counts fall through to regular traversal. CPU uses original primitive IDs. GPU uses the existing fast floating-point triangle witness. Numerical agreement here does not prove equivalence for grazing rays or arbitrary scales.

## Reproduction

Windows Release, i7-13700KF, RTX 4070 Ti driver 621.47. Build rt_render and rt_dxr in build-hybrid-preview-dxr and rt_nri_vk_gbuffer_probe in build-hybrid-preview-vulkan. From the repository root with DXC and glslangValidator available, run

    python experiments/renderer-performance/build_aux_frames.py
    python experiments/renderer-performance/bench_aux_frames.py out/interiors/kitchen/kitchen.rt out/classroom/room.rt out/interiors/studio/normal.rt

Use tools/render.py with --shadow-aux native|fixed|reinsert|dobb|both for individual runs. Standard offline scenes, no Studio-specific hair or lighting overrides. 1920x1080, depth 3, CPU 12 workers 1 spp, GPUs 2 spp, seed 42 where supported, Vulkan native sequence. Compare within each backend. Each mode started a separate process twice, in forward then reverse order. No resident viewport or cross-API speed comparison. Discarded an initial Vulkan logging attempt with interleaved output and reran the full backend with streams separated.

## Results

Mean of two times in ms (CPU render_ms, DXR gpu_dispatch_ms, Vulkan workload_ms). Memory range in MiB spans all modes, CPU process peak working set observed by polling or GPU local usage at instrumented markers. GPU peak allocations between markers are unknown.

| API | Scene | Native | Fixed BVH8 | Reinsert | DOBB | Both | Memory |
|---|---|---:|---:|---:|---:|---:|---:|
| cpu | Kitchen | 6434.40 | 6402.26 | 6569.60 | 6812.69 | 6440.34 | 796.1–796.5 |
| cpu | Classroom | 8479.22 | 8780.25 | 9544.58 | 9579.97 | 9453.38 | 209.2–210.3 |
| cpu | Junkshop | 3024.62 | 3020.14 | 3024.70 | 3004.74 | 3035.46 | 3436.6–3436.7 |
| dxr | Kitchen | 20.74 | 21.23 | 21.12 | 19.97 | 21.58 | 980.9–980.9 |
| dxr | Classroom | 22.85 | 20.93 | 23.31 | 22.19 | 22.46 | 429.3–429.3 |
| dxr | Junkshop | 20.05 | 22.15 | 20.67 | 21.00 | 20.45 | 1627.6–1627.6 |
| vulkan | Kitchen | 153.47 | 148.87 | 159.55 | 178.01 | 159.63 | 651.6–651.6 |
| vulkan | Classroom | 65.68 | 68.23 | 160.84 | 73.35 | 73.72 | 578.9–578.9 |
| vulkan | Junkshop | 329.46 | 325.33 | 314.16 | 308.25 | 326.72 | 804.3–804.3 |

[Raw runs](measurements/aux-frames.csv) record wall seconds through process exit, host and local bytes, auxiliary build ms and serialized bytes, moves and rotated nodes. Zero build/size indicates no tree. Linear RGB PFM RMSE and peak absolute error were zero versus the first native image of each API and scene. No high-spp quality claim. GPU serialized data grew from 4036 to 4072 bytes inside the same reserved space. CPU IDs add 256 bytes. The synthetic aux_frames_test.cpp checks all 64 IDs and both levels of bounds including a skewed case selecting nine rotations.

Kitchen, Classroom and Junkshop exchanged 8, 25 and 16 pairs respectively. Only Junkshop rotated a node (1/9). Kitchen DXR DOBB timings cannot be attributed to tighter bounds. Junkshop DXR combined improved on fixed but lost to native. Vulkan Junkshop DOBB beat native twice but lost to fixed on the reverse pass. Vulkan Classroom reinsertion ranged from 94 to 227 ms. Two trials cannot establish tail latency. Keep experimental switches opt-in and require repeatable improvements over both controls before changing defaults.

Sub1 af717442 (319, radiance interpolation) concerns interpolation error, outside the shadow witness experiment. No interpolation changes.
