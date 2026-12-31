# Studio shadow dispatch with 17 sources

Junkshop normal.rt with its normal.wfl sidecar, RTX 4070 Ti 621.47, Windows MSVC Release, 1920x1080, adaptive 12 spp setting, depth 4, seed 42, native strands and quality glass. Keep the [prior placement](studio-wfl17.md) fixed. No denoiser. The default offline Production GPU memory Auto route changes the independent shadow dispatch only. No filename or device matching.

Run experiments/renderer-performance/bench_wfl_stages.py with Python from the repository root, passing the scene, a fresh output directory per batch and the arguments below. [Raw records](measurements/studio-wfl17-stages.csv).

- diagnostic — stages base root hair hair root base
- screen — resident base lean tail inline 32 128 fiber links base
- confirm — resident base auto auto base
- stages — stages base auto

## GPU attribution

The diagnostic and stages batches timestamp frame six after five resident warmups. Each triple in timing_ms is intersection, shading including light choice, and shadow dispatch for one bounce, summed across samples. These exclude final resolve. The diagnostic means in ms were

|API|Intersection|Shading|Shadow|Bounces 2–4 across all stages|
|---|---:|---:|---:|---:|
|DXR|69.78|50.40|100.32|173.27|
|Vulkan|62.79|55.83|117.48|183.70|

Later bounces include specular and transmission. They overlap the three columns. They measure secondary transport work, not just diffuse GI or the indirect filter. Masking the strand instance reduced shadow time to 12.82 / 16.21 ms and total traced work to 74.49 / 84.82 ms. Truncating the light tree to one decision reduced shading to 34.61 / 35.76 ms. Both ablations change paths, adaptive work and visibility. These are sensitivity tests, not isolated function timings or valid images. Never use their speed as a production result.

## Selection

Screening compared separate lightweight shadows, final-bounce and full fusion, 32/128 shadow threads, precomputed strand radius and link reuse. Radius precomputation changed Vulkan pixels (max 0.000839). A separate tight strand bound probe changed both outputs (max 3.0045 / 2.0005). Both rejected. The old DXR quality shader ignored the radius/link flags. The screen uses rebuilt quality variants and checks activation. A group of 8x4 in DXR and 8x16 in Vulkan replaces 8x8 for shadows only. Primary and shading queues stay 8x8.

Resident timing_ms contains all six GPU frame intervals including resolve. Speed is the average of two process medians over frames 2–6. Peak is the largest per-process WDDM GPU Process Memory Dedicated Usage observation across both launches including setup (10 ms sleep plus collection, may miss short spikes). No inference about physical peak from end-of-frame allocation. Compare final float RGB to the same API's base image only.

|API|Base ms|Auto ms|Base peak MiB|Auto peak MiB|Max abs / RMSE|
|---|---:|---:|---:|---:|---:|
|DXR|232.683|218.906|1014.09|1014.09|0 / 0|
|Vulkan|249.394|233.889|1450.70|1418.70|0 / 0|

The additional stages pair measured shadow time 95.38 to 83.04 ms on DXR and 119.82 to 101.39 ms on Vulkan. No consistent peak reduction: Vulkan 128 threads reached 1483 MiB during screening. Small sample, unlocked clocks, one scene and seed, no general speed guarantee. The profile checks and both Release targets passed. Project #138 and sub1 #22 unchanged, sub1 af717442. No new third-party code.
