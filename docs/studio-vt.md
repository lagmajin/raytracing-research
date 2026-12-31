# Virtual texturing for static Vulkan Wavefront

The optional GPU memory setting virtual extends [ray-hot](studio-hot.md) on the standard path. No hard-coded scene or GPU routing. Use the same working directory as the other renderer performance experiments. For example, run twice with

    python tools/render.py out/interiors/studio/normal.rt out/junk-vt.pfm --backend vulkan --pipeline standard --gpu-memory virtual --spp 2 --depth 3

This intentionally omits the WFL sidecar to match the earlier standard benchmark. Using the Studio pipeline would change lighting and materials. The option is not for live camera motion, WFL, auxiliary studies or guide export.

## Working set

The shader looks up pages of 64 linear FP32 RGBA entries (1 KiB each). All four bilinear taps resolve individually, including wrapped and cross-page taps. A zero page-table entry reads the full host-visible source and atomically marks the miss in a separate bitmap. The renderer copies that bitmap once after the submitted workload. No pixel readback is needed for page selection. The next launch packs only marked pages from current source data. This is software address translation with inter-launch feedback, not hardware sparse binding or in-frame streaming.

The disk cache in out/studio-vt stores a byte per page and never stores addresses or texels. Its key includes the root scene bytes, parent directory, sample count, depth, seed and page size. A camera edit starts a new set. Edits to referenced assets can leave extra pages in the set. The source is rebuilt each time, so a stale set does not substitute stale colors. A truncated mask starts cold. The set is cumulative per key, with no automatic disk eviction. The native path bypasses paging if the atlas fits one page or a packed allocation including the table would not save memory. CPU staging still requires the full atlas.

## Measurements

RTX 4070 Ti, driver 621.47, Release x64, 1920x1080, 2 spp, depth 3. Static GPU path, identical six-frame batch with one final image. Each GPU number excludes the first frame and takes the median of five intervals. The table shows individual medians and their mean. Wall is process launch through export and exit. Local memory is observed at completion, not peak. Error compares all RGB values in the final linear PFM to the first base image per series and scene. These short runs are subject to GPU clock and load variation.

Build the Vulkan target and experiments/renderer-performance/build_aux_frames.py. Run experiments/renderer-performance/bench_vt.py with the following arguments in order. The initial benchmark driver tried to resolve trailing flags as paths after emitting all the measurements. The argument loop now skips flags before resolving paths. No timed work or image checks changed. Use normal.rt from out/interiors/studio, kitchen.rt from out/interiors/kitchen and room.rt from out/classroom. Normal is Junkshop, room is Classroom.

- lights-vt uses normal.rt --lights with a single testLight quad added to a temporary sibling file for lit. This intentionally alters visibility and lighting. The difference column is not an accuracy regression here.
- vt uses normal.rt kitchen.rt room.rt. Cold starts with no pages, warm reuses feedback. The initial version copied staging data from the mapped buffer.
- vt-gather uses normal.rt kitchen.rt --gather. The extra shader issues all four page-table lookups before handling misses. The timing spread was too large to promote it.
- vt-final repeats vt after staging directly from the CPU source and bypassing tiny atlases. The auxiliary shader was built before factoring out the offset lookup.
- vt-release uses normal.rt kitchen.rt room.rt --release with the final CMake shader binaries and the vt-final masks. Base is ray-hot. The direct comparison uses forward then reverse order. A follow-up vt-repeat series runs normal.rt --release --repeat with four starts per mode in ABAB-BABA order to check timing variability. These release measurements determine the decision.

[Individual observations and timestamps](measurements/studio-vt.csv). Page fields are resident / total / new misses. Bypass reports the page count.

| Series | Scene | Mode | Medians ms | Mean ms | Local MiB | Wall s | Pages | Max error |
|---|---|---|---|---|---|---|---|---|
| lights-vt | normal | base | 16.70 / 16.55 | 16.62 | 1540.0 | 9.363 |  | 0 |
| lights-vt | normal | lit | 20.95 / 20.48 | 20.72 | 1540.1 | 9.382 |  | 155 |
| vt | normal | base | 6.68 / 6.93 | 6.80 | 1540.0 | 9.221 |  | 0 |
| vt | normal | cold | 56.95 | 56.95 | 1010.3 | 10.657 | vt_pages=0/544769/291092 | 0 |
| vt | normal | warm | 6.84 / 7.14 | 6.99 | 1294.5 | 11.338 | vt_pages=291092/544769/0 | 0 |
| vt | kitchen | base | 25.45 / 26.24 | 25.84 | 752.7 | 4.666 |  | 0 |
| vt | kitchen | cold | 34.82 | 34.82 | 651.4 | 4.521 | vt_pages=0/104259/51080 | 0 |
| vt | kitchen | warm | 27.23 / 27.13 | 27.18 | 701.3 | 5.119 | vt_pages=51080/104259/0 | 0 |
| vt | room | base | 30.25 / 28.67 | 29.46 | 482.8 | 4.396 |  | 0 |
| vt | room | cold | 26.02 | 26.02 | 482.9 | 5.242 | vt_pages=0/1/0 | 0 |
| vt | room | warm | 28.17 / 28.19 | 28.18 | 482.9 | 4.430 | vt_pages=0/1/0 | 0 |
| vt-gather | normal | base | 16.14 / 16.16 | 16.15 | 1540.0 | 9.467 |  | 0 |
| vt-gather | normal | warm | 16.74 / 17.34 | 17.04 | 1294.5 | 11.268 | vt_pages=291092/544769/0 | 0 |
| vt-gather | normal | gather | 6.57 / 16.92 | 11.75 | 1294.5 | 11.331 | vt_pages=291092/544769/0 | 0 |
| vt-gather | kitchen | base | 25.57 / 23.61 | 24.59 | 752.7 | 4.440 |  | 0 |
| vt-gather | kitchen | warm | 26.84 / 25.85 | 26.35 | 701.3 | 5.476 | vt_pages=51080/104259/0 | 0 |
| vt-gather | kitchen | gather | 28.11 / 11.20 | 19.66 | 701.3 | 5.684 | vt_pages=51080/104259/0 | 0 |
| vt-final | normal | base | 16.76 / 6.87 | 11.81 | 1540.0 | 9.481 |  | 0 |
| vt-final | normal | cold | 57.22 | 57.22 | 1010.3 | 11.583 | vt_pages=0/544769/291092 | 0 |
| vt-final | normal | warm | 7.07 / 7.13 | 7.10 | 1294.5 | 9.823 | vt_pages=291092/544769/0 | 0 |
| vt-final | kitchen | base | 22.83 / 21.99 | 22.41 | 752.7 | 4.166 |  | 0 |
| vt-final | kitchen | cold | 34.44 | 34.44 | 651.4 | 4.596 | vt_pages=0/104259/51080 | 0 |
| vt-final | kitchen | warm | 22.41 / 21.50 | 21.95 | 701.3 | 4.264 | vt_pages=51080/104259/0 | 0 |
| vt-final | room | base | 13.00 / 12.59 | 12.80 | 482.8 | 3.500 |  | 0 |
| vt-final | room | cold | 13.23 | 13.23 | 482.8 | 3.270 | vt_bypass=1 | 0 |
| vt-final | room | warm | 12.56 / 27.06 | 19.81 | 482.8 | 3.460 | vt_bypass=1 | 0 |
| vt-release | normal | base | 6.96 / 16.88 | 11.92 | 1540.0 | 8.902 |  | 0 |
| vt-release | normal | warm | 17.15 / 17.40 | 17.28 | 1294.5 | 9.504 | vt_pages=291092/544769/0 | 0 |
| vt-release | kitchen | base | 25.87 / 23.56 | 24.72 | 752.7 | 4.855 |  | 0 |
| vt-release | kitchen | warm | 25.69 / 26.10 | 25.89 | 701.3 | 5.476 | vt_pages=51080/104259/0 | 0 |
| vt-release | room | base | 12.25 / 30.74 | 21.49 | 482.8 | 4.689 |  | 0 |
| vt-release | room | warm | 29.00 / 30.14 | 29.57 | 482.8 | 4.857 | vt_bypass=1 | 0 |
| vt-repeat | normal | base | 6.48 / 6.65 / 6.94 / 6.73 | 6.70 | 1540.0 | 9.034 |  | 0 |
| vt-repeat | normal | warm | 7.24 / 7.57 / 7.02 / 8.12 | 7.49 | 1294.5 | 9.965 | vt_pages=291092/544769/0 | 0 |

## Interpretation

Junkshop's normal.rt is not a full Studio workload. Its companion file lists 17 lights and is intentionally excluded here. The standard Vulkan log reports 0 direct lights for Junkshop, 4 for Kitchen and 6 for Classroom. See wfLights in shaders/path_wave.glsl and the lightCount branch in include/path_wave.inc. A zero count skips the sampled direct-light branch and its shadow work. Adding one test emitter raised the mean from 16.62 to 20.72 ms in the separate ABBA control. Geometry, occlusion and output changed too, so this does not isolate shadow traversal time. A larger BVH can cost more to build and still shade faster. Triangle count alone does not predict GPU time.

The virtual mode is an opt-in VRAM tradeoff. Keep ray-hot available for speed and do not promote VT to a default. Kitchen saved 51.4 MiB and Junkshop saved 245.5 MiB versus ray-hot, while Classroom bypasses a one-page atlas. The first full batch fetched from host memory throughout. Transfer savings cannot be interpreted as speed savings. The initial 6.74 ms target was not sustained.

Run python experiments/renderer-performance/check_vt.py to exercise the native cache with a deterministic textured scene. The 4,096-page test first marked 3,350 pages, then missed zero. Removing one active page gave exactly one miss. Truncating the mask forced a fresh working set. All outputs matched ray-hot exactly.
