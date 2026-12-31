# Native strand traversal and cache probes

Windows, RTX 4070 Ti (621.47), MSVC Release, Junkshop normal.rt with 17 lights and 51,328 procedural strands. Production wavefront at 1920 × 1080, adaptive 12 spp, depth 4, seed 42, no denoiser. Reproduce with local scene and companion files:

```
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/fiber17a resident selected forest axis axis-stable bundle direct-cell forest-axis forest-axis-stable selected bundle-count cell-count
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/fiber17b resident selected direct-cell bundle bundle direct-cell selected
```

[Raw frames and image errors](measurements/fiber17.csv). Median GPU ms for resident frames 2–6 of each launch, averaged across repeats within each batch. Peak process dedicated GPU memory sampled about every 10 ms including startup, maximum over launches, short peaks may be missed. Linear RGB versus first selected frame output of the same API/batch (final PFM of first launch). Display uses positive x/(1+x) then sRGB. Equal settings, not equal time or comparison to ground truth.

|Batch|API|Mode|GPU ms|Peak MiB|Worst RMSE|Max channel error|Changed display pixels|
|---|---|---|---:|---:|---:|---:|---:|
|a|dxr|selected|209.67|1014.09|0|0|0|
|a|dxr|forest|206.25|1014.25|0.0025227|2.0188|33947|
|a|dxr|axis|219.22|1014.09|8.8893e-06|0.01281|39|
|a|dxr|axis-stable|220.97|1014.09|8.8893e-06|0.01281|39|
|a|dxr|bundle|227.68|1124.84|1.1911e-10|1.1921e-07|0|
|a|dxr|direct-cell|217.02|1124.84|1.1911e-10|1.1921e-07|0|
|a|dxr|forest-axis|213.04|1014.25|0.0025227|2.0188|33954|
|a|dxr|forest-axis-stable|211.90|1014.25|0.0025227|2.0188|33954|
|a|vulkan|selected|230.70|1418.70|0|0|0|
|a|vulkan|forest|214.42|1485.77|0.0024824|2.007|33973|
|a|vulkan|axis|260.59|1421.51|5.6009e-06|0.010026|33|
|a|vulkan|axis-stable|257.30|1421.51|5.6009e-06|0.010026|33|
|a|vulkan|bundle|242.53|1545.26|0|0|0|
|a|vulkan|direct-cell|239.09|1545.26|0|0|0|
|a|vulkan|forest-axis|236.62|1424.02|0.0024824|2.007|33985|
|a|vulkan|forest-axis-stable|227.79|1424.02|0.0024824|2.007|33985|
|b|dxr|selected|211.34|1014.09|0|0|0|
|b|dxr|direct-cell|219.23|1124.84|1.1911e-10|1.1921e-07|0|
|b|dxr|bundle|222.15|1124.84|1.1911e-10|1.1921e-07|0|
|b|vulkan|selected|226.98|1418.70|0|0|0|
|b|vulkan|direct-cell|229.63|1609.82|0|0|0|
|b|vulkan|bundle|232.97|1545.26|0|0|0|

* selected uses existing auto (DXR stable, Vulkan 128). Forest uses --fiber-blas spatial, recursively splits strand centers along the widest axis into 13 BLAS of at most 4096 primitives. Traversal order can affect attenuation and adaptive decisions. Reject for local HDR deviations.
* --fiber-shadow axis stores normalized axis and length in existing strand fields for the shadow intersection. Axis-stable adds the adaptive guard. CPU precomputation changes FP rounding. Neither combined variant restores parity.
* --fiber-shadow direct-cell keeps the coarse lookup and validation only. Separate diagnostic runs (bundle-count, cell-count) accumulate eligible queries, probes and accepted reuses per pixel on GPU. DXR 80,668,599 queries, Vulkan 80,668,435. Both had zero accepted hits in either mode. Probes fell from 161,337,198 and 161,336,870 respectively to one per query. This measures reuse after validation, not hash occupancy. No guarantee of matching results for scenes with hits. No change to production defaults. Two launches per mode in B cannot resolve small timing differences reliably.
* Source check at start and end: renderer #138, sub1 #22 and 95d5da7b unchanged. No external code imported.
