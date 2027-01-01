# Studio shadow visibility study

The [VisCache README](https://github.com/ManuelKugelmann/VisCache/tree/cdcfefce949624d399c2903ccb1887dd5480995a)
describes distance monotonicity and prediction with correction. See also
[Clarberg and Akenine-Möller, EGSR 2008](https://fileadmin.cs.lth.se/graphics/research/papers/2008/vc/vc_slides.pdf)
on visibility correlation and control variates. Independent implementation
of two principles. No third-party code, hash grid, or cross-pixel sharing.
The upstream repository's top-level code license was not established.

## Isolation

Use a Studio .rt with matching .wfl. Rebuild the renderer and quality glass
Wavefront shaders together. For each backend, e.g.

```powershell
python tools/studio_visibility.py scene.rt output dxr base distance correct both distance-counts correct-counts both-counts
python tools/studio_visibility.py scene.rt output vulkan base distance correct both distance-counts correct-counts both-counts
```

Resident.begin accepts visibility = distance, correct or both and optional
visibility_counts. Native settings are RT_STUDIO_VISIBILITY and presence
of RT_STUDIO_VIS_COUNTS. Only use native production base, indirect filter,
static beauty. History resets each 16-sample batch. Each pixel owns its
last tested segment. The service frame index remains independent. The
exclusive indirect pilot plus independent sampling tag combination is
reserved and rejected for other experiments.

* Distance stores origin, direction and signed query limit. Matching
  FP32 origin and direction bits, fixed tMin, masks and scene are required.
  A full transmission prefix certifies shorter intervals. A blocker within
  the previous limit certifies longer intervals. This deliberately uses
  the tested limit rather than an any-hit distance. Partial transmission
  invalidates the entry. This argument assumes deterministic occlusion,
  with no guarantee of floating-point equivalence at grazing boundaries.
* Correction protects primary and strong contributions. For indirect
  unoccluded peak below 0.04 after sample normalization, predict zero
  after blockage, or full transmission after a clear segment within
  dot > 0.95 and no farther than the previous endpoint. Otherwise trace.
  An independent hash stream returns prediction P half the time, and
  2X-P otherwise, with X the original contribution after its limiter.
  The conditional mean equals X for ideal independent coins. Negative
  residuals are retained. This does not prove an unbiased final image
  through adaptive stopping, filtering or display conversion.
* Extra storage is one float4 per pixel for correction, two for distance
  or both (31.64 / 63.28 MiB at 1080p, allocation arithmetic). Diagnostics
  reserve one more float4. RGB counts requests, certified skips and
  stochastic skips only for the separate phase-2 shadow queue. These
  exclude other visibility calls, including inline lighting paths.

## Classroom results on RTX 4070 Ti

1920 x 1080, 512 spp (32 batches of 16), depth 5, seed 42. Same smooth
Beckmann portal scene as the corner-normal study. GPU ms are medians
of three resident draws, excluding startup, OIDN, readback and PNG.
Grouped trials, DXR base/distance/correct/both, Vulkan both/base/distance/correct.
Not a multi-seed variance test. Saved Cycles 1024 linear reference for
HDR RMSE, Cycles 512 OIDN Standard for display MAE in 8-bit levels.

|API and mode|GPU ms|HDR RMSE|Display MAE|Shadow requests skipped|
|---|---:|---:|---:|---:|
|DXR off|5235.8|.113806985|7.56199|0|
|DXR distance|5590.1|.113806985|7.56199|0|
|DXR correct|5450.5|.113807194|7.56213|139743269|
|DXR both|5664.1|.113807194|7.56213|139743269|
|Vulkan off|4826.5|.113800990|7.56947|0|
|Vulkan distance|5063.1|.113800990|7.56947|0|
|Vulkan correct|4915.2|.113801230|7.56976|139732974|
|Vulkan both|5067.8|.113801230|7.56976|139732974|

Separate counter draws accumulated all batches (the pilot reset each
batch and was discarded). DXR 1444244723 requests and Vulkan 1444291827.
Zero exact hits, so this scene does not exercise a positive certificate.
Distance and off PFM hashes match per API, as do both and correct.
Correction vs off HDR RMSE .00018274 / .00018269. The signed estimator
preserved similar quality here but 9.68% fewer queued traces did not
offset the extra work. Cache traffic and divergent execution are
hypotheses, not isolated timings. Leave all modes off. Sub1 63cb3cd5,
issues #52/#32 and sub1 #22/#10 unchanged. No new relevant source port.
