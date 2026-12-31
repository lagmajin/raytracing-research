# Shadow traffic guided native strands

Ray Studio Production WFL. --fiber-blas guided runs a separate pilot on cache miss, stores a local profile and renders with a new layout. --fiber-blas oriented64 bypasses profiling. Auto only selects layouts after calibration. No online rebuilding in the middle of a resident animation. Cached traffic may become stale with camera or geometry edits not represented by the profile metadata. This affects layout efficiency. Keep the same geometry and world-space intersection routines.

GPU pilot routes 49 (DXR stable) and 50 (Vulkan). Per shadow query, a bitset counts an instance at most once if at least one procedural candidate reaches the shader. The two other counters count callbacks and positive finite-cylinder tests. Visits are ray-instance pairs, not unique rays, hardware node tests or all geometric crossings. Early termination can hide later intersections. The measured hit rate is hits / callbacks. Sum (callbacks - hits) * (1 + visits / callbacks) over nonempty bundles per spatial leaf, then choose 16, 32, 48 or 64 directions at 5%, 20%, 60% of mean work. Heuristic only. Incremental farthest seeds cache each nearest-axis score.

A separate pilot reads back one diagnostic PFM. Its histogram uses up to 1024 TLAS slots including nonhair instances, at least 8192 pixels, 4096-strand leaves, integer counters and float export (reject values at or above 2^24). Unsupported pilot results fall back to 32. Avoid pilots large enough to overflow 32-bit counters. The six-frame diagnostic batch had median GPU times over frames 2-6 of 102.02 ms DXR and 115.97 ms Vulkan, peaks 1196.92 and 1619.82 MiB. These are not end-to-end startup costs.

## Reproduction

MSVC Release, RTX 4070 Ti 621.47, Junkshop normal.rt, 17 WFL lights, 1920x1080 adaptive 12 spp setting, depth 4 seed 42. Final linear RGB before denoising or tone mapping. Each resident process renders six frames, one output, measured using median GPU timestamps of frames 2-6. Excludes CPU clustering, AS construction, readback and saving. Peak WDDM process dedicated memory includes setup, sampled about every 10 ms. Short peaks can be missed. Tests in mirrored order, compare only within API.

~~~powershell
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/visits17a resident selected pilot oriented32 guided oriented64 oriented64 guided oriented32 dense-reference-count plan-reference-count max-reference-count
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/visits17b resident selected leaf4096 oriented64 guided oriented32 oriented32 guided oriented64 leaf4096 selected --calibrate
~~~

[Raw launches](measurements/visits17.csv), [pilot per bundle](measurements/visits17-pilot.csv), [independent diagnostic](measurements/visits17-counts.csv). Plan digits are multiples of 16. In both APIs 11 leaves selected 64 and two selected 48, 800 instances vs 416 and 832. No change in issued queries, DXR 152236584, Vulkan 152232392.

## Results

Median of four per-launch medians (all launches, including transitions), maximum sampled process peak across four. All final linear comparisons had RMSE and maximum absolute error zero. Seeds fixed within each API (Vulkan internal sequence).

| API | layout | ms | shadow candidates | peak MiB | qualified launches |
|---|---|---:|---:|---:|---:|
| DXR |32|100.08|118707549|1023.30|1|
| DXR |guided|98.38|92538749|1031.69|3|
| DXR |64|99.28|89356060|1032.03|2|
| Vulkan |32|113.08|123015022|1513.51|3|
| Vulkan |guided|109.61|95976028|1477.23|3|
| Vulkan |64|108.07|92443199|1545.24|4|

The DXR pilot saw 15047168 ray-instance pairs and 23788046 positive tests. Vulkan saw 15529113 and 25021827. Both callback totals matched independent 32-direction counters exactly. The hit fraction is per callback, not per ray. DXR guided had 14 of 20 warm frames below 100 ms. DXR 64 had a 176.899 ms launch median during a load transition. The small timing differences are not guaranteed wins across devices or loads. VRAM peaks varied, particularly on Vulkan.

B alone yielded no DXR profile and selected Vulkan 64. Feeding the combined A+B beauty rows to the same studio_fiber.save selector with the pilot plan selected DXR guided and Vulkan 64. It compares with the existing spatial DXR or single Vulkan baseline and excludes load transitions. These local choices are not global defaults. No new related issue or sub-study observed at the study boundaries (#138 and sub #22).

The offline command needs --fiber-blas auto --fiber-shadow auto --gpu-memory auto --scene-memory auto to match this calibration. Confirmed fresh CLI loads of 800 DXR and 832 Vulkan instances. With the default original GPU memory policy the existing fallback was used instead. Explicit guided pilot smoke tests also rendered 1920x1080 with a different DXR seed and Vulkan 10 spp.
