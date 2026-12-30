# From process launch to a saved full HD image

This benchmark reuses the [authored scene conversions](authored.md), not the clay benchmark. It measures the cost a caller pays to launch a new renderer and get an image on disk. The timer ends at process exit, so it includes teardown as well as saving. It does not measure a physical disk flush.

Windows, RTX 4070 Ti, driver 621.47, Release builds. Blender 5.0.1 OptiX, Mitsuba 3.9.1 CUDA RGB. 1920 × 1080, 16 spp on Kitchen, 16 averaged frames on Classroom, adaptive 16 spp cap on Junkshop. Camera, lights, shaders, seeds, output dimensions and sample settings are fixed within each A/B pair. The process starts fresh, OS and driver caches are not flushed. No persistent scene or BLAS cache was requested.

## Results

Median seconds, three launches per path. The reference engine is marked ★. Columns measure complete programs. They are not equal-quality comparisons.

| Scene | Baseline | Fast | Time saved | Cycles | Mitsuba |
|---|---:|---:|---:|---:|---:|
| Kitchen DXR | 2.405 | 1.718 | 28.5% | 2.480 | 0.877 ★ |
| Classroom Vulkan | 6.196 | 2.924 | 52.8% | 2.019 ★ | 1.086 |
| Junkshop Vulkan | 5.322 | 4.102 | 22.9% | 4.958 ★ | 1.508 |

All 18 custom PFM outputs matched the corresponding previous authored image byte for byte. The decoded Classroom PNG also matched across modes. Junkshop finished before Cycles but had greater linear RMSE (0.10833 vs 0.05042). The Mitsuba Classroom port still has bright outliers. See the [full-resolution images](authored.md).

### Selected stage medians in milliseconds

Each cell gives baseline → fast. A dash indicates an unmeasured or inapplicable stage.

| Stage | Kitchen | Classroom | Junkshop |
|---|---:|---:|---:|
| Scene load | 1082 → 545 | 2717 → 1043 | 2089 → 2003 |
| Device setup | 190 → 241 | 159 → 172 | 176 → 178 |
| CPU BVH or light preparation | — | 889 → 0.58 | 2.71 → 2.69 |
| Geometry or vertex expansion | 146 → 155 | 201 → 121 | 1081 → 435 |
| Vulkan ray resources | — | 860 → 870 | 571 → 613 |
| Pipeline creation | 196 → 196 | 1.9 → 1.9 | 2.04 → 1.18 |
| GPU AS build | 15.6 → 13.4 | 2.06 → 2.04 | 31.0 → 29.8 |
| GPU dispatch or workload | 122 → 112 | 137 → 137 | 475 → 419 |
| PFM output | 19 → 19 | 499 → 98 | 533 → 121 |
| PFM read, display conversion and PNG | — | 314 → 250 | — |

The pipeline moves synchronous texture work outside scene loading on Kitchen and Classroom. Median background texture times were 67 and 187 ms. Device creation took longer while overlapping loading. Junkshop still spends about two seconds decoding its scene. No shader changes were made, so GPU timing variation is not evidence of a faster tracing kernel.

## What changed

- Kitchen uses a bounded batch of up to 32 small OBJ files with at most six workers. It applies the existing normal transform even for identity instances. Ordered merging preserves primitive and emitter IDs. Other transforms and named objects use the existing path. DXR overlaps device initialization and texture decoding with scene preparation.
- Classroom reads inline triangle numbers directly, retaining the scalar parser for diagnostics. Its GPU-only Vulkan path prepares lights without building a redundant CPU BVH. The PNG encoder uses compression level one. File size may increase.
- Both Vulkan cases count triangles and quads before expanding vertices, trading a linear scan for fewer allocations and copies. Studio also reserves bounded space for subsequent strand meshes. Packed output uses row copies from mapped memory before converting RGBA to RGB. Supersampling still resolves all subsamples.

## Measurement contract

Three pairs run in AB, BA, AB order. Each mode's total is the median of the three process times. The native and converted external engines are timed separately in alternating order. The timings include each adapter's own image output and process overhead. Offline bridge preparation and image scoring are excluded. Process and GPU times cannot be compared interchangeably.

The benchmark rejects a changed SHA-256 digest of any output PFM, and checks decoded PNG pixels on Classroom. It rescored the last image of each path against the same native 128 spp reference with unclipped linear RGB RMSE. These checks cover the measured scenes only. Other inputs can vary through decimal conversion, and temporary geometry buffers and batched writes may raise peak memory. The faster path stays opt-in.

The [raw measurements](startup-results.json) label CPU wall intervals with startup_ and GPU timestamps separately. Scene time includes synchronous texture loading when enabled. Asynchronous texture work and device creation can overlap. Texture wait measures only the remaining join. Ray resources include pipeline creation, which is also reported separately. Vulkan output includes reading mapped pixels. DXR starts the output timer after copying its RGB values. PNG time includes reading the PFM. Never add overlapping medians to estimate the total.

## Reproduction

Prepare the [full-resolution inputs and references](authored.md#reproduce), set BLENDER and MITSUBA_PY as there, and rebuild rt_dxr and rt_nri_vk_gbuffer_probe in the existing Release directories. The driver script inherits those paths. The port adapter overwrites its EXRs under out/authored. Use a new results directory for every run.

~~~powershell
python experiments/parity/startup.py out/boot-final kitchen classroom junkshop --references
& $env:MITSUBA_PY experiments/parity/score_startup.py out/boot-final
python tests/fast_scene_load.py out/public-build/Release/rt_render.exe
~~~

To use the fast preset outside the comparison, set RT_FAST_LOAD=1 in the environment of the authored adapter. Unset it for the baseline. Set RT_STARTUP_PROFILE=1 to log CPU stage timings. For direct executable use, also pass --pipeline-setup on the supported GPU paths to enable concurrent startup. The Classroom and Kitchen adapters add the flag for the preset. Studio already uses it in both modes.

## Related work

The sub1 update 286f7942 tests Gauss–Radau quadrature. It does not address startup or file loading. No transfer was tested and the source manifest was not advanced.
