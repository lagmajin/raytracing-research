# Reusing primary intersections under film shift (Vulkan, opt-in)

A limited application of discrete ray correspondence (provable-skips 414/416).
For a static pinhole projection, fixed origin, basis, scene and sample grid, a
shifted pixel at p uses the original ray at p + frame * step. Read its 16-byte
hit only for integral, in-bounds coordinates. Otherwise run the original
intersection and edge handling. Keep the original cache immutable after setup.
Recompute shading, secondary paths and shadows with the current output seeds.
This does not certify visibility under camera translation, rotation, lens jitter
or object motion. Rebuild after such changes. No DXR change.

Build Release rt_projected_vk and rt_nri_vk_gbuffer_probe in
build-hybrid-preview-vulkan. With the room_shutter scene prerequisites run
python experiments/renderer-performance/room_film.py then
python experiments/renderer-performance/room_film_review.py from the root.
Use --film-step DX DY with filmtrace or filmreuse (--fixed-primary).
Offsets are in 3840 x 2160 samples before 2x2 reduction to 1920 x 1080.
Additional hit storage is 126.56 MiB. RTX 4070 Ti, Windows driver 621.47.

| Step | Scene | Full ms | Reuse ms | Median paired time reduction | Eligible |
|---|---|---:|---:|---:|---:|
|16,-8|Bathroom|4.488|4.015|11.7%|98.05%|
|16,-8|Kitchen|5.655|5.173|8.8%|98.05%|
|-3.5,1.25|Bathroom|4.518|4.351|4.5%|33.23%|
|-3.5,1.25|Kitchen|5.621|5.475|3.1%|33.23%|
|4096,0|Bathroom|5.247|5.184|0.9%|16.67%|
|4096,0|Kitchen|5.135|5.061|1.1%|16.67%|

Resident GPU timestamps, medians of six-frame batch means. Alternate order,
discard two warmup pairs including initial fill, retain 14 pairs, exclude final
unpaired capture. No loading, AS build, pipeline setup, readback, resize or
display in timings. Each sweep resets to zero, so even the last control reuses
frame zero. Fractional steps align at frames zero and four. Only the final HDR
of each sweep was compared to an independent full trace. All six hashes match,
RMSE zero. This finite test does not establish equality for arbitrary offsets.

Following sub1 113, inspect ratios of summed times by order and lag-one
correlation of paired differences (-0.55 to +0.33). Neither independence nor a
confidence interval is assumed. Both orders save over 2% for the first two
steps, but neither control passes that gate. Leave disabled by default.
Wavelet coefficient filtering is deferred as it changes the output estimator.

[Samples](measurements/room-film.json) and [order checks](measurements/room-film-review.json).
