# Selective Vulkan residency

[Previous memory study](studio-heap.md). This experiment targets standard global Wavefront rendering with no Studio sidecar active. Use --pipeline standard explicitly for a benchmark file with a WFL sidecar. This intentionally ignores that extra lighting just as in the original all comparison. Do not compare against a WFL render.

* all is the unchanged control with local geometry and shading buffers, pooled static allocations, BLAS compaction and staging retirement.
* hot keeps the original 160-byte raster stream host-visible and uses the existing 32-byte ray ABI for BLAS and Wavefront shading. The GPU repeatedly reads FP32 positions, shading normals and UVs. Texture, triangle and material buffers remain local. No coordinate quantization or material approximation. This selection is based on the fields consumed by each pass, not a shader counter per byte. The extra host stream and the one-time raster draw over host memory have costs outside the timed intervals.
* metadata additionally leaves the texture atlas host-visible. This is a CLI experiment.
* ray-hot tests local packed vertices with full-ray primary mode and no raster pass. This changes the primary mode and is evaluated separately.

The hybrid path checks the shader ABI before use. The measured native.wave and native.wave.ray32 binaries matched the corresponding Release CMake shaders byte for byte. Use the existing profile tuner with --gpu-allocations on standard Vulkan inputs to compare eligible modes. No scene-name dispatch.

## Reproduction

RTX 4070 Ti, driver 621.47, Release, 1920x1080, 2 spp, depth 3, seed 42. Run from the repository root after building Vulkan and the auxiliary frame shaders. Each launch submits the same six static samples of the frame, then exports one linear PFM. The first frame warms up the device. Each table entry lists the remaining five-frame medians by launch, their mean, final process-local memory (not peak), launch through export and exit, and maximum absolute RGB difference against the first all PFM of that series. No live GUI, WFL, animation or convergence comparison. Wall times include shader preparation. Clocks and background contention were uncontrolled.

    $env:BENCH_HOT='1'
    python experiments/renderer-performance/bench_gpu_memory.py vulkan out/interiors/studio/normal.rt out/interiors/kitchen/kitchen.rt out/classroom/room.rt
    $env:HOT_REPEAT='1'
    python experiments/renderer-performance/bench_gpu_memory.py vulkan out/interiors/studio/normal.rt
    $env:HOT_REPEAT='0'
    $env:HOT_RAY='1'
    python experiments/renderer-performance/bench_gpu_memory.py vulkan out/interiors/studio/normal.rt out/interiors/kitchen/kitchen.rt out/classroom/room.rt

[Raw measurements](measurements/studio-hot.csv). Trials use ABC-CBA. Paired uses ABAB-BABA as a follow-up after observing large timing differences. The full-ray series uses AB-BA with its own controls. Normal is Junkshop, room is Classroom.

| Series | Scene | Mode | Medians ms | Mean ms | Local MiB | Wall s | Max error |
|---|---|---|---|---|---|---|---|
| trials | normal | all | 7.05 / 15.33 | 11.19 | 2882.5 | 9.907 | 0 |
| trials | normal | hot | 15.87 / 16.43 | 16.15 | 1710.7 | 9.850 | 0 |
| trials | normal | metadata | 113.44 / 109.95 | 111.70 | 1178.7 | 10.503 | 0 |
| trials | kitchen | all | 10.83 / 23.13 | 16.98 | 1451.9 | 4.203 | 0 |
| trials | kitchen | hot | 10.79 / 11.31 | 11.05 | 923.4 | 4.322 | 0 |
| trials | kitchen | metadata | 26.83 / 26.78 | 26.81 | 821.6 | 4.951 | 0 |
| trials | room | all | 24.63 / 12.48 | 18.56 | 875.4 | 3.389 | 0 |
| trials | room | hot | 12.23 / 27.86 | 20.04 | 653.4 | 3.592 | 0 |
| trials | room | metadata | 26.53 / 12.12 | 19.33 | 653.5 | 3.366 | 0 |
| paired | normal | all | 6.83 / 7.17 / 6.97 / 7.04 | 7.00 | 2882.5 | 8.819 | 0 |
| paired | normal | hot | 6.81 / 6.86 / 6.59 / 6.82 | 6.77 | 1710.7 | 9.229 | 0 |
| ray | normal | all | 6.84 / 6.91 | 6.87 | 2882.5 | 8.332 | 0 |
| ray | normal | ray-hot | 6.78 / 6.69 | 6.74 | 1540.0 | 7.761 | 0 |
| ray | kitchen | all | 22.88 / 25.12 | 24.00 | 1451.9 | 4.214 | 0 |
| ray | kitchen | ray-hot | 22.39 / 24.75 | 23.57 | 752.7 | 3.975 | 0 |
| ray | room | all | 28.18 / 28.42 | 28.30 | 875.4 | 4.071 | 0 |
| ray | room | ray-hot | 27.78 / 28.11 | 27.94 | 482.8 | 3.827 | 0 |

## Decision

All 38 exports matched their series control exactly. The first Junkshop sweep did not reproduce 6.96 ms reliably even on all. In the additional paired runs hot reduced local memory by 40.7% while averaging 6.77 ms, but added about 0.41 s to wall time. Keeping textures on the host cost over 100 ms per frame on Junkshop. Exclude metadata from calibration.

For speed-oriented standard Vulkan rendering prefer ray-hot. It saved 699 MiB in Kitchen, 393 MiB in Classroom and 1343 MiB in Junkshop versus all. All three paired mean wall times decreased. The GPU differences are small relative to the variation across runs. The 6.74 ms Junkshop mean is not a sustained frame guarantee. The conservative GUI auto setting remains lean because it uses still less VRAM. Both hot modes are selectable and included in opt-in Balanced calibration. These results do not establish image equivalence for arbitrary content. The direct ray mode may change primary visibility with other shaders.

    python tools/render.py out/interiors/studio/normal.rt out/standard.pfm --pipeline standard --backend vulkan --gpu-memory ray-hot --spp 2 --depth 3
