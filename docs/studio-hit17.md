# First divergence in native strand queries

Windows, RTX 4070 Ti (621.47), MSVC Release, Junkshop normal.rt with 17 lights and 51,328 procedural strands. Production wavefront at 1920 × 1080, adaptive 12 spp, depth 4, seed 42, no denoiser. Reproduce with local scene and companion files:

```
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/hit17a resident selected compare-single compare-linear compare-spatial forest forest-linear selected
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/hit17d resident selected compare-single compare-linear compare-spatial forest forest-linear selected forest forest selected
```

[Raw frames and image errors](measurements/hit17.csv). Median GPU ms for resident frames 2–6 of each launch, averaged across repeats within each batch. Peak process dedicated GPU memory sampled about every 10 ms including startup, maximum over launches, short peaks may be missed. Linear RGB versus first selected frame output of the same API/batch (final PFM of first launch). Display uses positive x/(1+x) then sRGB. Equal settings, not equal time or comparison to ground truth.

|Batch|API|Mode|GPU ms|Peak MiB|Worst RMSE|Max channel error|Changed display pixels|
|---|---|---|---:|---:|---:|---:|---:|
|a|dxr|selected|476.16|1014.09|0|0|0|
|a|dxr|forest|477.15|1014.25|0.0025227|2.0188|33947|
|a|dxr|forest-linear|540.20|1014.25|0.0034014|4.545|39626|
|a|vulkan|selected|559.31|1418.70|0|0|0|
|a|vulkan|forest|526.94|1485.77|0.0024824|2.007|33973|
|a|vulkan|forest-linear|589.37|1421.77|0.0033605|4.548|39401|
|d|dxr|selected|201.85|1014.09|0|0|0|
|d|dxr|forest|187.78|1014.25|0|0|0|
|d|dxr|forest-linear|225.16|1014.25|0|0|0|
|d|vulkan|selected|410.25|1483.26|0|0|0|
|d|vulkan|forest|464.08|1453.20|0|0|0|
|d|vulkan|forest-linear|577.03|1421.20|0|0|0|

A and D use the same diagnostic harness. A predates the committed-distance guard. To reproduce A restore the direct commit/generate calls in wfNativeMasked and use committed instance + primitive ID for strand shading as in fe9d09f. Batch D is the final implementation. B was excluded because manual recompilation missed the active checker/ray32 variants. C tested a geometry hash that still produced ties. The benchmark validates six resident frame intervals. During development the diagnostic parser rejected cumulative sample indices beyond 11. Its range check now covers six groups of 12 and the full run was restarted. No performance thresholds or scene settings changed.

### What changed

The old procedural test checked against the original ray extent even when traversal had already shortened the ray. Only submit a strictly closer intersection. For equal FP32 distances between strands, keep the original source ordinal as the secondary key. Use that candidate for shading without changing the committed distance. The pre-sort ordinal occupies a spare native strand UV word on DXR and ids.z on Vulkan. No additional per-strand allocation. This does not define a new rule for equal-distance triangle pairs.

On DXR a distance-only diagnostic with the closer test reduced 130,254 first spatial differences to 1,032. All 1,032 remaining pairs had identical FP32 distances. The stable secondary key addresses that residual ambiguity. A change in output relative to the old single BLAS is expected. Neither image is a ground-truth reference.

### First divergence per pixel

For each diagnostic run, the renderer creates two sets of procedural instances aliasing the same strand data. Mask 1 selects a single BLAS, mask 2 selects the candidate layout. Triangles are visible to both. Spatial sorting happens before both builds so IDs are comparable within each pair, not across different layouts. For each pixel, record only the first differing path event. The code compares closest ID and t for primary and continuation queries. For shadow rays it compares opaque blocking, then counts and additive 32-bit ID checksums on clear segments. This checksum can collide. A zero count here does not certify every shadow ray, subsequent paths after divergence or arbitrary scenes. Diagnostic frames and the duplicated acceleration structures are excluded from timing and peak memory comparisons.

|Batch|API|Comparison|Closest|Shadow count|ID sum only|Opaque|First closest sample, bounce, x, y, single ID, other ID|
|---|---|---|---:|---:|---:|---:|---|
|a|dxr|compare-single|0|0|0|0|-|
|a|dxr|compare-linear|147915|0|0|0|[0, 0, 1251, 331, 3160633, 3160761]|
|a|dxr|compare-spatial|130254|0|0|0|[0, 0, 1249, 332, 3180311, 3180310]|
|a|vulkan|compare-single|0|0|0|0|-|
|a|vulkan|compare-linear|148060|0|0|0|[0, 0, 1251, 331, 3160633, 3160761]|
|a|vulkan|compare-spatial|130175|0|0|0|[0, 0, 1249, 332, 3180311, 3180310]|
|d|dxr|compare-single|0|0|0|0|-|
|d|dxr|compare-linear|0|0|0|0|-|
|d|dxr|compare-spatial|0|0|0|0|-|
|d|vulkan|compare-single|0|0|0|0|-|
|d|vulkan|compare-linear|0|0|0|0|-|
|d|vulkan|compare-spatial|0|0|0|0|-|

### Decision

* In D, selected is the corrected single BLAS. Forest splits spatially into 13 BLAS, forest-linear maintains original order. Comparing A and D spatial images directly changes 43,655 DXR and 43,408 Vulkan display pixels (linear RMSE 0.0041522 and 0.0041150). This is a closest-hit correction, not a claim of equal output to the old renderer.
* Across batches GPU load changed substantially. Do not infer speedup from A versus D. DXR in D: all three forest medians below all three single medians (about 7% less GPU time on average). Enable spatial in Ray Studio Paths > Hair BLAS Auto for offline DXR Production WFL beauty. Small suffixes up to 4096 strands remain one BLAS. The CLI stays explicit via --fiber-blas spatial; Light Mix, AOV and live modes do not get the UI override.
* Vulkan D had a large mid-run timing change. E repeated selected/forest/forest/selected on Vulkan alone (540.00/203.94/490.41/536.82 ms, zero HDR differences). The load swings exceed the expected gain. Keep Vulkan spatial manual. Do not attribute sampled memory excursions to BLAS size alone.
* Research check: renderer #138, sub1 #22 and 95d5da7b unchanged over this run. The interpolation-grid change is unrelated to strand closest hits. No source checkpoint advanced.
