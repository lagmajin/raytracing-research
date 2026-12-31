# Integrated candidate extraction and triangle pre-splitting

Independent fixed-capacity experiment inspired by [Embree pre-splitting](https://github.com/RenderKit/embree/blob/cee974a7c2b7d281c00165ecfc530f3dde4405e6/kernels/builders/primrefgen_presplit.h) (Apache-2.0). See [the previous builder comparison](aux-builders.md) for the motivation and binary build instructions.

## Controls

The standard offline Production path accepts --shadow-aux with the following modes. There are no scene names or device checks in the selection logic.

1. native disables the auxiliary tree.
2. fixed performs the original independent top-64 scan.
3. inline collects the same candidates during CPU index initialization, DXR face processing or Vulkan triangle metadata generation. Cached Vulkan metadata skips that loop and falls back to the independent scan.
4. split retains the 56 largest candidates and spends eight references splitting triangles with high summed projected box area minus projected triangle area. This implementation bisects the longest edge once, without Embree's Morton grid. The two references have tighter bounds and identical original triangle data. Sacrificing eight distinct candidates may increase fallback work.
5. inline_split combines 3 and 4.

All auxiliary modes retain 64 leaf slots. Only a positive world-space intersection can finish the shadow test. The native traversal handles misses. In the synthetic test each retained source triangle was sampled at 66 barycentric locations. Each location had to be covered by both levels in at least one reference. We also compared the original FP32 witnesses and checked byte equality between separate and integrated builds. This finite check does not prove all floating-point shadow decisions correct.

## Reproduction and timing

    $env:AUX_BUILDERS='2'
    python experiments/renderer-performance/bench_aux_frames.py out/interiors/kitchen/kitchen.rt out/classroom/room.rt out/interiors/studio/normal.rt

Release on Windows, i7-13700KF 12 workers, RTX 4070 Ti 621.47, 1920x1080 depth 3, CPU 1 spp, GPU 2 spp, seed 42 where supported and native Vulkan sequence. Standard static scenes with Junkshop normal.rt. Two processes per mode in forward and reverse order. Compare within one API. DXR dispatch, Vulkan workload and CPU render timers have different scopes. No resident viewport timing or independent high-spp comparison.

[Raw data](measurements/aux-split.csv). Columns give two-run means in the order above. Wall time includes process startup through exit. Builder time excludes native and measures the standalone shadowEight call. In integrated modes it measures only the remaining work after extraction. Loop span lists inline and inline_split, from first to last visit including the existing geometry work. Neither timer isolates the marginal cost of extraction. Use wall time to check whether work shifted elsewhere. Memory is the range of observed GPU local usage at markers or CPU process peak working set. Transient GPU peaks are unknown.

| API | Scene | Render ms | Wall s | Standalone ms | Loop span ms | MiB |
|---|---|---|---|---|---|---|
| dxr | Kitchen | 21.76 / 21.17 / 20.94 / 21.74 / 20.66 | 2.00 / 1.93 / 1.89 / 1.87 / 1.82 | 18.19 / 0.19 / 19.20 / 0.20 | 65.34 / 58.40 | 980.9-980.9 |
| dxr | Classroom | 21.56 / 21.30 / 22.28 / 22.55 / 23.08 | 1.47 / 1.55 / 1.61 / 1.47 / 1.56 | 7.96 / 0.18 / 8.77 / 0.19 | 29.78 / 30.42 | 429.3-429.3 |
| dxr | Junkshop | 20.30 / 20.60 / 20.34 / 20.69 / 20.60 | 4.89 / 4.74 / 4.79 / 4.79 / 4.77 | 41.32 / 0.14 / 43.34 / 0.25 | 144.88 / 141.62 | 1627.6-1627.6 |
| vulkan | Kitchen | 175.31 / 153.13 / 147.73 / 151.03 / 150.85 | 6.53 / 6.50 / 6.42 / 6.63 / 6.52 | 20.00 / 0.15 / 15.87 / 0.15 | 65.25 / 65.69 | 651.6-651.6 |
| vulkan | Classroom | 65.01 / 146.91 / 78.33 / 67.08 / 67.62 | 4.39 / 4.59 / 4.49 / 4.44 / 4.37 | 7.58 / 0.10 / 7.60 / 0.15 | 30.67 / 28.62 | 578.9-578.9 |
| vulkan | Junkshop | 325.31 / 318.67 / 325.71 / 312.27 / 308.56 | 14.79 / 14.95 / 14.95 / 15.02 / 15.13 | 43.98 / 0.20 / 44.75 / 0.19 | 160.96 / 180.41 | 804.3-804.3 |
| cpu | Kitchen | 7434.36 / 7311.03 / 7347.97 / 7429.84 / 7401.91 | 10.62 / 10.34 / 10.38 / 10.43 / 10.47 | 15.35 / 0.19 / 15.46 / 0.21 | 16.61 / 16.91 | 796.1-796.4 |
| cpu | Classroom | 9124.44 / 9426.81 / 9376.10 / 9324.30 / 9294.19 | 12.50 / 12.87 / 12.78 / 12.69 / 12.60 | 7.83 / 0.17 / 7.57 / 0.22 | 8.37 / 7.46 | 209.3-210.7 |
| cpu | Junkshop | 2961.22 / 2767.05 / 2796.09 / 2766.91 / 2742.65 | 10.66 / 10.50 / 10.39 / 10.42 / 10.26 | 41.63 / 0.18 / 39.66 / 0.24 | 38.90 / 38.92 | 3436.6-3436.7 |

Sub1 af717442 on interpolation bounds remains unrelated to this change. The issue heads at the start of the study were #138 and sub1 #22.

## Decision

The 90 linear PFM images had zero RMSE and peak difference against the first native output per scene and backend. All integrated runs used the intended geometry loop, and split runs produced eight duplicate references. This does not validate the Vulkan metadata cache fallback on a cache hit.

Keep these options experimental. Integration eliminates one separate scan but still performs the area and heap work. DXR Junkshop standalone time dropped from 41.32 to 0.14 ms, while wall time went from 4.74 to 4.79 seconds. Inline alone preserves the same candidate tree and GPU shader as fixed. Differences between those GPU timings cannot be attributed to a new traversal algorithm. Vulkan Junkshop combined beat native on the forward trial and lost on the reverse trial. DXR Kitchen combined was promising but DXR Classroom regressed. No general change to renderer defaults is justified by these two-run measurements.
