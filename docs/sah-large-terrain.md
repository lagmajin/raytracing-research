# Large mixed scene SAH bin sweep (#15 follow-up)

## Candidate

Earlier Issue #15 runs cover 900 spheres, 12 layers of 756 spheres, the Cornell room, and a 14 × 14 light scene. A separate terrain test reached 100,352 floor triangles. This follow-up scales that waving floor to 384 × 384 cells, or 294,912 triangles, while retaining the room, occluders, and area emitters from `many_lights.rt`. This tests a larger BVH and a mixed scene without changing renderer code.

## Conditions and result

The terrain uses the existing height function and 2⁻¹⁸ vertex quantization. The generated input is 46.8 MB. Render conditions are 64 × 64, 4 spp, depth 5, seed 149, stratified camera, AVX2, near-auto, single worker. Bins 4/8/16/32 each ran in shuffled order for seven separate processes. Outer wall time is measured around each complete renderer process: scene parsing, BVH/light build, rendering, and PFM/metadata output. `build_ms` is the renderer's build timer; `render_ms` is its internal frame timer. Exact PFM file bytes, including header, were identical across all 28 renders. Raw process rows and medians are in [sah-large-terrain.json](measurements/sah-large-terrain.json).

| bins | wall ms | build ms | render ms | BVH nodes | packed nodes | active BVH bytes | box tests | primitive tests |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 1367.5 | 204.0 | 23.94 | 193,499 | 25,434 | 23,778,368 | 2,005,158 | 359,462 |
| 8 | 1358.7 | 208.1 | 24.62 | 193,719 | 28,476 | 25,155,264 | 2,004,838 | 380,818 |
| 16 | 1373.0 | 222.5 | 23.15 | 187,951 | 20,489 | 21,207,936 | 1,977,795 | 380,817 |
| 32 | 1389.2 | 237.0 | 23.24 | 180,747 | 18,729 | 19,958,400 | 1,972,506 | 383,350 |

Bin 4 builds 18.5 ms faster than bin 16, but renders 0.79 ms slower and uses 12.1% more active BVH memory. Bin 32 reduces active memory 5.9% against bin 16, but adds 14.4 ms of build time and does not render faster in these runs. Bin 8 has the shortest whole-process median by 14 ms against bin 16, mostly because of build time; it renders 1.47 ms slower and uses 18.6% more BVH memory. Wall-time spread was several tens of milliseconds and includes the large input parse, so that small total-time ordering is not a robust win.

All bin variants produce byte-identical images and matching ray counts. This single 294,912-triangle scene does not identify a consistent winner: lower bins cut build cost, 16 bins render fastest, and 32 bins use less memory. Keep the default at 16; the tradeoff depends on rebuild frequency, render count, and memory budget. The experiment measures CPU BVH building and traversal, not GPU acceleration.

## Reproduction

From the project root, run:

```powershell
.venv\Scripts\python.exe tools\bench_sah_large_terrain.py
```

The script generates `out/sah-large-terrain/terrain-384.rt`, runs the four bins in shuffled order for seven rounds, asserts exact PFM byte equality, and writes raw and summarized JSON. No production source files were changed.
