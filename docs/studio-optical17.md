# Order-independent strand transmission

Windows, RTX 4070 Ti (621.47), MSVC Release, Junkshop normal.rt with 17 lights and 51,328 procedural strands. Production wavefront at 1920 × 1080, adaptive 12 spp, depth 4, seed 42, no denoiser. Reproduce with local scene and companion files:

```
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/optical17a resident selected optical forest-optical forest-linear-optical forest-linear forest selected
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/optical17b resident selected optical optical selected
```

[Raw frames and image errors](measurements/optical17.csv). Median GPU ms for resident frames 2–6 of each launch, averaged across repeats within each batch. Peak process dedicated GPU memory sampled about every 10 ms including startup, maximum over launches, short peaks may be missed. Linear RGB versus first selected frame output of the same API/batch (final PFM of first launch). Display uses positive x/(1+x) then sRGB. Equal settings, not equal time or comparison to ground truth.

|Batch|API|Mode|GPU ms|Peak MiB|Worst RMSE|Max channel error|Changed display pixels|
|---|---|---|---:|---:|---:|---:|---:|
|a|dxr|selected|217.01|1014.09|0|0|0|
|a|dxr|optical|210.35|1014.09|1.1911e-10|1.1921e-07|0|
|a|dxr|forest-optical|192.79|1014.25|0.0025227|2.0188|33947|
|a|dxr|forest-linear-optical|241.26|1014.25|0.0034014|4.545|39626|
|a|dxr|forest-linear|240.54|1014.25|0.0034014|4.545|39626|
|a|dxr|forest|205.48|1014.25|0.0025227|2.0188|33947|
|a|vulkan|selected|236.69|1451.26|0|0|0|
|a|vulkan|optical|245.91|1421.51|0|0|0|
|a|vulkan|forest-optical|228.83|1424.02|0.0024824|2.007|33973|
|a|vulkan|forest-linear-optical|263.21|1424.02|0.0033605|4.548|39401|
|a|vulkan|forest-linear|261.68|1421.20|0.0033605|4.548|39401|
|a|vulkan|forest|217.53|1421.20|0.0024824|2.007|33973|
|b|dxr|selected|220.49|1014.09|0|0|0|
|b|dxr|optical|225.22|1014.09|1.1911e-10|1.1921e-07|0|
|b|vulkan|selected|237.92|1483.26|0|0|0|
|b|vulkan|optical|249.37|1486.08|0|0|0|

* selected uses the current defaults (DXR stable, Vulkan 128). optical uses --fiber-shadow optical. For a uniform achromatic material, count intersected strands first and reproduce the repeated FP32 product only for unblocked rays. No adaptive shadow cutoff. This does not accelerate every ray. For varying RGB, accumulate per-channel negative log2 transmission in unsigned integers with 23 fractional bits, saturated at depth 150. Each sum fits uint32; clamping at every step preserves permutation invariance of the quantized sum. Quantization, log2/exp2 and subnormal behavior do not reproduce arbitrary floating-point products exactly. The scalar permutation check (check_fiber_optical.py) is independent of GPU evaluation and does not certify colored GPU results.
* forest means --fiber-blas spatial, forest-linear means --fiber-blas contiguous (same input order); each uses 13 BLAS. Suffix -optical enables the new estimator. Holding layout fixed is essential. Neither reduction ensures the same set of intersections or closest-hit shading across layouts. We have not isolated the exact source of different hits or adaptive decisions. Reject both layouts for output changes. Batch B repeats single BLAS in reverse order. Keep optical opt-in unless speed is repeatable at matching quality.
* Paired same-layout HDR checks (A, optical vs existing estimator for each layout): Vulkan identical for all three. DXR max absolute error 1.192093e-7 for all three, with 754, 701, 726 different linear pixels for single, spatial, contiguous respectively. This isolates the larger cross-layout differences from the reduction itself.
* Renderer #138, sub1 #22 and 95d5da7b unchanged. No external code imported.
