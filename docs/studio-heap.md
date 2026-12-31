# Static GPU scene memory in Ray Studio

Use Paths > GPU memory or pass --gpu-memory to tools/render.py. The GUI defaults to auto. The CLI keeps original for reproducible existing jobs. All backends use the same scene inputs as before. There are no model or adapter name checks.

| Setting | Static scene memory |
|---|---|
| auto | All for DXR or lean for Vulkan on standard offline Production beauty with default placement, otherwise original |
| original | Existing launch policy including any balanced preparation history |
| local | Existing device-local copies of scene buffers |
| pool | Local with one packed heap for immutable shading data |
| pack | Local with post-build triangle BLAS compaction |
| release | Local with pipelined setup and early retirement or reuse of staging and build scratch |
| all | Pool, pack and release together |
| lean | Pack and release without requesting local copies. Studio files that already use local data retain it. |

Local and pool also work with the live service, which already requests local data. The other experimental settings use offline beauty. Guide exports and Light Mix have separate paths. The six-frame batch below tests GPU residency, not GUI presentation.

DXR allocates a buffer-only heap, suballocates aligned non-overlapping placed resources for geometry metadata, materials, bins, spheres, photometry and eligible lights, and retains separate GPU addresses. Vulkan packs material records, triangle metadata and texture data in binding order using the intersection of compatible memory types, each required alignment and dedicated allocation checks. Unsupported group allocations fall back to separate resources. Neither path changes the shader ABI or reorders primitives.

The driver controls internal BVH layout. Pack requests compactable static triangle builds, queries actual size, copies the BLAS and replaces the instance address before TLAS build. Vulkan extends the existing single-mesh, single-instance implementation. Interactive builds and persistent BLAS cache routes are excluded. With available budget counters, skip the compact copy when a second allocation would consume the reserved 32 MiB margin. This is a snapshot, not a guarantee against paging. DXR releases promoted upload references after the build fence. Vulkan can reuse wave scratch and flushes the build before dropping pending copies and separate scratch. Release includes scheduling changes. Its wall difference cannot be assigned to the allocator alone. No forced OS pinning or eviction.

## Measurements

Release x64, RTX 4070 Ti, driver 621.47. Same standard path, 1920x1080, 2 spp, depth 3, seed 42. Kitchen, Classroom (room) and Junkshop (normal.rt, standard path without WFL) use the paths below. Run the APIs separately after building the native auxiliary frame shaders as in [the previous study](studio-obj.md).

    python experiments/renderer-performance/bench_gpu_memory.py vulkan out/interiors/kitchen/kitchen.rt out/classroom/room.rt out/interiors/studio/normal.rt
    $env:BENCH_LEAN='1'
    python experiments/renderer-performance/bench_gpu_memory.py vulkan out/interiors/kitchen/kitchen.rt out/classroom/room.rt out/interiors/studio/normal.rt

Repeat both commands with dxr, clearing BENCH_LEAN before the first command. Each series runs in forward then reverse order. The lean series uses a fresh original control. Each process submits six static frames, with one final PFM. GPU values are the two medians of the last five intervals and their mean. Wall includes startup, six frames and export. Local memory is mean process-local usage at completion, not peak or heap request size. Error is maximum absolute RGB float difference to the first image of that series and API. Two starts cannot establish statistical significance. GPU clocks and background work were not locked. DXR shader build activity overlapped part of the Vulkan series. See [raw observations](measurements/studio-heap.csv).

| API | Scene | Mode | GPU medians ms | Mean ms | Wall s | Local MiB | Max error |
|---|---|---|---|---|---|---|---|
| dxr | kitchen | original | 20.72 / 21.48 | 21.10 | 1.990 | 980.9 | 0 |
| dxr | kitchen | local | 11.04 / 11.19 | 11.12 | 1.915 | 1129.6 | 0 |
| dxr | kitchen | pool | 11.08 / 11.27 | 11.18 | 1.841 | 1129.8 | 0 |
| dxr | kitchen | pack | 11.28 / 11.14 | 11.21 | 1.902 | 968.2 | 0 |
| dxr | kitchen | release | 11.51 / 10.97 | 11.24 | 1.526 | 1071.4 | 0 |
| dxr | kitchen | all | 11.14 / 11.61 | 11.38 | 1.573 | 910.2 | 0 |
| dxr | room | original | 21.66 / 22.35 | 22.00 | 1.614 | 429.3 | 0 |
| dxr | room | local | 12.24 / 11.88 | 12.06 | 1.621 | 491.8 | 0 |
| dxr | room | pool | 11.98 / 12.16 | 12.07 | 1.550 | 492.0 | 0 |
| dxr | room | pack | 12.10 / 11.99 | 12.05 | 1.641 | 428.8 | 0 |
| dxr | room | release | 12.47 / 11.78 | 12.13 | 1.383 | 467.3 | 0 |
| dxr | room | all | 12.19 / 12.30 | 12.24 | 1.494 | 404.5 | 0 |
| dxr | normal | original | 19.89 / 20.43 | 20.16 | 4.830 | 1627.6 | 0 |
| dxr | normal | local | 6.59 / 6.09 | 6.34 | 4.782 | 1957.2 | 0 |
| dxr | normal | pool | 6.09 / 6.70 | 6.40 | 4.767 | 1957.5 | 0 |
| dxr | normal | pack | 6.51 / 6.55 | 6.53 | 4.706 | 1597.5 | 0 |
| dxr | normal | release | 6.71 / 6.56 | 6.63 | 3.778 | 1828.0 | 0 |
| dxr | normal | all | 6.40 / 6.64 | 6.52 | 3.954 | 1468.6 | 0 |
| dxr | kitchen | control | 20.53 / 21.02 | 20.78 | 1.906 | 980.9 | 0 |
| dxr | kitchen | lean | 21.29 / 21.15 | 21.22 | 1.597 | 761.3 | 0 |
| dxr | room | control | 22.06 / 21.82 | 21.94 | 1.607 | 429.3 | 0 |
| dxr | room | lean | 23.56 / 21.89 | 22.72 | 1.497 | 341.8 | 0 |
| dxr | normal | control | 21.30 / 20.81 | 21.05 | 4.898 | 1627.6 | 0 |
| dxr | normal | lean | 19.80 / 20.12 | 19.96 | 3.895 | 1138.7 | 0 |
| vulkan | kitchen | original | 44.65 / 47.55 | 46.10 | 7.908 | 651.6 | 0 |
| vulkan | kitchen | local | 11.45 / 23.23 | 17.34 | 7.315 | 1546.5 | 0 |
| vulkan | kitchen | pool | 23.38 / 22.84 | 23.11 | 7.671 | 1546.4 | 0 |
| vulkan | kitchen | pack | 24.23 / 26.80 | 25.51 | 7.498 | 1481.2 | 0 |
| vulkan | kitchen | release | 26.22 / 24.36 | 25.29 | 4.830 | 1517.4 | 0 |
| vulkan | kitchen | all | 25.42 / 26.27 | 25.85 | 5.276 | 1451.9 | 0 |
| vulkan | room | original | 34.96 / 26.45 | 30.70 | 6.092 | 578.9 | 0 |
| vulkan | room | local | 28.76 / 30.47 | 29.61 | 5.430 | 912.0 | 0 |
| vulkan | room | pool | 13.17 / 12.99 | 13.08 | 5.097 | 911.9 | 0 |
| vulkan | room | pack | 12.37 / 29.00 | 20.69 | 4.788 | 887.7 | 0 |
| vulkan | room | release | 12.74 / 12.37 | 12.56 | 3.424 | 899.7 | 0 |
| vulkan | room | all | 26.42 / 25.69 | 26.06 | 3.654 | 875.4 | 0 |
| vulkan | normal | original | 76.47 / 79.00 | 77.73 | 16.682 | 804.3 | 0 |
| vulkan | normal | local | 7.34 / 7.06 | 7.20 | 14.874 | 3094.3 | 0 |
| vulkan | normal | pool | 7.12 / 7.16 | 7.14 | 15.026 | 3094.2 | 0 |
| vulkan | normal | pack | 7.25 / 6.64 | 6.94 | 14.931 | 2947.3 | 0 |
| vulkan | normal | release | 7.34 / 6.87 | 7.10 | 9.590 | 3029.7 | 0 |
| vulkan | normal | all | 6.84 / 7.08 | 6.96 | 9.554 | 2882.5 | 0 |
| vulkan | kitchen | control | 43.28 / 44.27 | 43.78 | 6.570 | 651.6 | 0 |
| vulkan | kitchen | lean | 43.01 / 44.00 | 43.50 | 4.464 | 557.1 | 0 |
| vulkan | room | control | 24.96 / 26.21 | 25.59 | 4.591 | 578.9 | 0 |
| vulkan | room | lean | 24.33 / 23.94 | 24.14 | 3.730 | 542.4 | 0 |
| vulkan | normal | control | 75.45 / 74.88 | 75.16 | 15.405 | 804.3 | 0 |
| vulkan | normal | lean | 76.43 / 75.74 | 76.09 | 9.927 | 592.7 | 0 |

## Decision

All 96 final images matched their corresponding controls exactly. This is a fixed-sample regression check, not evidence of convergence to ground truth. Applying the existing tune_preparation.choose rule to the paired wall, resident median and completion memory observations, even at local ratio 1.0, selects all on DXR in the main sweep and lean on Vulkan in the separate sweep for each scene. The gate requires exact images, at least 2% wall savings after the memory penalty and no more than 2% GPU slowdown in either pair. No scene identity is used in the policy.

* DXR all reduced wall time, resident GPU time and local usage on all three inputs. Moving reads to local memory contributed most of the GPU difference. The pool by itself did not consistently help. Packing adds CPU fence waits and is primarily useful to recover memory.
* Vulkan all reduced GPU time but added 800, 297 and 2078 MiB versus original. Keep it selectable. Lean reduced local usage and wall time in all three pairs. Its Junkshop resident mean rose 1.2%, so it is not a universal throughput improvement. Kitchen and Classroom had large between-start variation. Do not compare lean against the first sweep.
* The automatic GUI choice is for standard offline beauty only. Live presentation, WFL, motion, other devices, peak VRAM and large-scale eviction behavior remain unverified. The standalone CLI keeps its previous default. Use --gpu-memory auto to reproduce the GUI choice. Balanced users can calibrate locally with python tools/tune_preparation.py scene.rt --backend dxr --gpu-allocations --memory-ratio 1 and matching spp/depth. That calibration uses single renders and its own controls, not these batch results.
