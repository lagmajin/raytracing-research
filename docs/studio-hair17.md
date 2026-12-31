# Hair shadow experiments with 17 Studio lights

Run with the same normal.rt, normal.wfl, RTX 4070 Ti (621.47), Windows MSVC Release and [resident protocol](studio-wfl17-stages.md). Ray Studio Production, GPU memory Auto, 1920×1080, adaptive 12 spp setting, depth 4, seed 42, six frames, no OIDN. Reference shadow workgroups are 32 threads DXR and 128 Vulkan. The 17 sources feed the Light Tree. No asset-specific policy is used.

## Modes

Use tools/render.py with --fiber-shadow on offline Production WFL GPU beauty renders. The default keeps the prior path. Per pixel history is reset before the first shadow dispatch of each frame. A later dispatch consumes at most one cached partial segment. Both caches use the original ray query on misses. Neither stores opaque blockers.

* transmit stores origin, length, direction and scalar transmittance. Exact segment match only. Two extra float4 planes (63.28 MiB).
* knots stores an emitter endpoint, direction, total transmission and nearest/farthest fiber depths measured from the light. This is a sparse two-knot deep shadow map private to each film lane, not a full atlas shared by nearby pixels. Reject receivers inside the depth interval or beyond the original ray length. Endpoint tolerance 0.002 and lateral tolerance 0.001 scene units can miss thin blockers. Three additional planes (94.92 MiB). Zero error in one test does not prove correctness or even a useful hit rate.
* tau16 and tau10 truncate at transmittance at most 2^-16 and 2^-10. Optical depth adds as transmission multiplies. For the achromatic 0.8 × 0.909 factor this takes at least 35 or 22 intersections. The existing first-layer scaling can tighten the cutoff. No log in the traversal loop. Unknown or noncontractive transmission falls back to full traversal. This bounds omitted transmission only, not the adaptive final pixel.
* light groups shadow work by two low bits of the chosen light ID in the existing 64-path local queue. Collisions are allowed. tau16-light also truncates. No change to light probability or sample order per pixel.
* tau-safe derives a per-channel threshold from the absolute FP32 accumulator times 2^-26 divided by the absolute incident contribution, capped at 0.001. For secondary rays take the smaller magnitude across beauty and indirect sums. This targets contributions below the rounding margin of finite normal FP32 values, not a proof for subnormals, exceptional values, or other output layers.

## Reproduction

Pass the scene, a separate empty output directory, then the following arguments to experiments/renderer-performance/bench_wfl_stages.py. [Raw observations](measurements/hair17.csv) include all trials. Each timing is the median of GPU intervals 2–6. Report means of launch medians and maxima of per-process WDDM dedicated memory sampled about every 10 ms plus collection overhead. Brief peaks may be missed. Images are compared within API against the first control in the batch. RGB8 uses nonnegative x/(1+x), sRGB encoding and rounding. Linear RMSE uses the original PFM.

- a: resident auto transmit knots tau16 tau10 light tau16-light auto
- b: resident auto tau16-light light tau10 tau16 knots transmit auto
- c: resident auto tau16 tau16 auto
- d: resident auto tau-safe tau-safe auto

Other GPU activity was observed. Screen A included a Vulkan control at 543.8 ms and a later cache pass near 234 ms. Reverse screen B included DXR controls at 503.3 and 218.1 ms. These screens establish image differences, not a reliable speed ranking. Release compilation also overlapped parts of screening and C. Compare within the bracketed confirmation batches. No outlier removal.

## Decisions

|Batch C|Auto ms|tau16 ms|Auto / tau16 peak MiB|Linear RMSE|Changed RGB8 pixels|Max RGB8 channel delta|
|---|---:|---:|---:|---:|---:|---:|
|DXR|220.55|205.78|1014 / 1014|0.00002737|14|69|
|Vulkan|233.51|212.30|1451 / 1419|0.00003855|25|67|

The DXR reduction was 6.7%, Vulkan 9.1%. The base Vulkan peak also reached 1419 MiB on the second launch, so no memory saving is established. Tiny transmission error can affect subsequent adaptive work. A few large pixel deviations disqualify tau16 from the default. tau10 changed 146 / 186 RGB8 pixels. Grouping alone preserved output, but did not reliably shorten time. Combining with tau16 retained the same error. The caches matched the reference here and increased memory without a repeatable speed win. No cache hit rate claim.

Sub1 #22 reported a CPU interpolation-grid tradeoff at 95d5da7 (320), with setup outweighing the one-shot savings. No GPU strand evidence or code imported. Earlier unreviewed commits remain pending. Main issue #138 unchanged.

Batch D matched the baseline exactly in both APIs. DXR controls 476.53 / 469.83 ms vs tau-safe 477.54 / 212.12 ms cannot establish a benefit across the load change (1014 MiB for both). Vulkan controls 479.01 / 475.78 ms vs 463.05 / 486.42 ms (1483 vs 1422 MiB peak) likewise show no repeatable win. Keep all new profiles explicit. No tests on other seeds, scenes or hardware.
