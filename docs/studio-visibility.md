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

## Pre-queue roulette and temporal light feedback

Use the same setup with variants `base early neeat combined correct`.
Collect diagnostics separately with `early-counts neeat-counts combined-counts`.
Here R counts qualifying requests **before** thinning, G is zero and B
counts discarded requests. In these modes one extra float4 per pixel is
reserved even for early alone, with a separate float4 in diagnostic runs.

* Early skips payload writes and queue entries with probability 1/2
  for indirect shadow contributions below 0.04 in peak RGB after
  normalization. A negative light ticket marks survivors for doubling
  after the limiter. This is a zero-predictor specialization. It drops
  the old history lookup and changes eligibility, so the timing difference
  cannot be attributed solely to moving the branch.
* The neeat experiment implements the temporal feedback principle in
  [RTXPT's design](https://github.com/NVIDIA-RTX/RTXPT/blob/main/Docs/Design.md).
  See also [Adaptive Direct Illumination Sampling](https://cgg.mff.cuni.cz/~jaroslav/papers/2016-directillum/index.htm).
  Independent implementation. No RTX SDK source was imported. It uses
  one decaying, post-visibility primary lamp score per pixel across
  progressive batches. This is a subset, without RTXPT tile sharing,
  reprojection, or global baking. Only the existing daylight distribution
  (at least six lights with aperture metadata) mixes in feedback. Other
  proposals keep their previous probabilities. Camera resets clear history.
* Given original discrete PMF p, select the retained lamp with mass
  a = 0.25 score / (score + 0.05), otherwise sample p. For winner k use
  q(k) = (1-a)p(k) + a [k=retained]. For the same conditional emitter sample,
  apply p/q **after** the original throughput limiter, including shadowless
  lamps. Training uses the uncorrected, limited original return. An initial
  DXR trial instead limited the reweighted contribution, changing mean RGB
  from 0.220005 to 0.236589 and HDR RMSE from 0.113807 to 0.143678.
  The revised ordering preserves the original *limited* target in expectation.
  Run tests/studio_temporal_light.py for independent PMF and limiter checks.

### Classroom 512 spp, resident performance

Same hardware, export, seed, OIDN and references as above. Three consecutive
draws per mode, excluding startup, output and denoising. Final DXR order
neeat, combined, base, early. The previous correct path was measured
separately before that group. Vulkan order base, early, neeat, combined,
correct. Additional interleaved test below. No multi-seed inference.

| Variant | DXR GPU ms | Vulkan GPU ms | DXR linear RMSE | Vulkan linear RMSE |
|---|---:|---:|---:|---:|
| Base |5363.9|4853.8|.1138070|.1138010|
| Previous correct |5310.4|4965.7|.1138072|.1138012|
| Early |5268.9|4851.5|.1138072|.1138012|
| NEE feedback |5435.9|4966.2|.1138745|.1138682|
| Combined |5373.0|4867.4|.1138747|.1138684|

Early dropped 321776079 / 1444244723 DXR and 321804090 / 1444291827
Vulkan requests before enqueue. NEE feedback increased requests to
1515248595 and 1515318323 respectively. Combined removed the same
number as early from those larger queues. Separate diagnostics only.
The revised DXR temporal mean RGB was .220063 vs .220005 base.
No evidence for adopting temporal selection or the combination.

With two resident sessions in ABBAAB order (A base, B early), DXR
medians 5467.75 / 5200.29 ms and Vulkan 5057.32 / 4888.19 ms.
Early display MAE 7.56185 / 7.56964 vs base 7.56199 / 7.56947.
Keep early as a selectable optimization on both APIs. The grouped
Vulkan difference was negligible. Do not change production defaults
from one stationary scene. Issues #52/#32 and sub1 #22/#10 unchanged,
sub1 63cb3cd5 remains unrelated. No upstream code incorporated.
