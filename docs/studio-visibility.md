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

## Tile feedback and measured queue thinning

Run tools/studio_visibility.py as above with variants
`early auto tile occlusion all base auto-counts occlusion-counts all-counts`.
The comparison target is the fixed 50% thinning variant early. All new
modes are opt-in on both APIs and use the same one extra float4 per
pixel as the preceding feedback experiment. No scene-specific constants.

- Tile reads one previous champion for the entire 8x8 tile. A stride of
  37 modulo 64 rotates the donor across samples. Out-of-frame donors
  fall back to the requesting pixel. The primary shade dispatch reads
  prior records before shadow dispatch writes. No nearest-hit visibility
  result is reused. This is a shared proposal, not a spatial reservoir
  pass or a reproduction of the complete RTXPT NEE-AT system.
- Occlusion multiplies the feedback probability by (visible+1)/(tested+2).
  These per-champion counts decay by 15/16 on updates and reset when
  the winning lamp changes. Any positive transmission qualifies as visible.
  The original daylight proposal retains at least 75% of the mass.
- Auto uses the previous early eligibility threshold. At the start of
  each 24-batch period, compare 50% and 75% rejection in ABBAAB order.
  The faster-rejection option must save more than 1.5% by median GPU time
  or the conservative option wins. Missing timings revert to 50%.
  Measurements are resident GPU batch timestamps, not per-ray cost.
  No extra images, readbacks or discarded pilot samples. Surviving terms
  receive 2x or 4x after limiting. All combines occlusion and auto.
- Related [EARS](https://graphics.cg.uni-saarland.de/papers/rath-2022-ears.pdf)
  studies cost and variance. Here the control is a two-choice timing
  comparison with a fixed energy gate, not a variance-optimal EARS policy.
  RTXPT configuration reviewed at the pinned version in sources.json.
  The renderer does not import SDK code or reuse moving-camera history.

### Classroom check (RTX 4070 Ti)

1920x1080, 512 spp (32 resident batches of 16), seed 42, depth 5.
GPU milliseconds per image, median of three, excluding setup, OIDN
and file output. No changes to camera, materials or validation targets.

| variant | DXR | Vulkan |
|---|---:|---:|
| off | 5248.77 | 4964.29 |
| early | 5256.49 | 4844.01 |
| auto | 5142.70 | 4855.55 |
| tile | 5379.99 | 5002.92 |
| occlusion | 5330.33 | 4966.14 |
| all | 5173.75 | 4773.85 |

Separate instrumented auto draws rejected 452504047/1444244723
(DXR) and 452544126/1444291827 (Vulkan) before queue insertion.
Instrumentation can change the timing decision. These are not exact
counts for the timed beauty images. Tile feedback plus occlusion
raised Vulkan requests to 1498115442, offsetting some savings.

Interleaved ABBAAB replay (early vs auto) gave 5153.37 vs 5141.57 ms
on DXR and 4806.44 vs 4729.16 ms on Vulkan. Savings shrink on DXR
and change sign on Vulkan. Do not promote to default on this evidence.

Linear RGB RMSE against stored Cycles 1024 spp, then display MAE in
8-bit levels against stored Cycles 512 spp (OIDN, Standard):

| variant | DXR RMSE | Vulkan RMSE | DXR MAE | Vulkan MAE |
|---|---:|---:|---:|---:|
| off | .1138070 | .1138010 | 7.5620 | 7.5695 |
| early | .1138072 | .1138012 | 7.5619 | 7.5696 |
| auto | .1138075 | .1138015 | 7.5620 | 7.5697 |
| tile | .1138741 | .1138677 | 7.5627 | 7.5709 |
| occlusion | .1139004 | .1138940 | 7.5628 | 7.5710 |
| all | .1139010 | .1138945 | 7.5631 | 7.5712 |

Prefer auto for further experiments. Combined feedback slightly worsens
linear error on both APIs. No equal-quality speedup inferred from one seed.

## Wavefront traffic and shadow cost

Same Classroom conditions as above. Run tools/studio_visibility.py with
the scene, separate output directories, dxr or vulkan and base. Repeat
with --stages for per-batch timestamps. Do not time beauty with that flag.
Reference is 4264b11 with visibility off. No sample count or path depth change.
[Laine et al.](https://research.nvidia.com/publication/2013-07_megakernels-considered-harmful-wavefront-path-tracing-gpus)
motivate separating traversal and material costs. RTXPT unchanged on source
check. No imported code. Sub1 main 63cb3cd5 and latest issue list checked,
no new dependency pinned.

The 31% rejection is relative to requests, not the fixed policy already
rejecting about 22%. In separate initial six 16-spp batch probes before
the change, shadow time was about 24-26 ms on DXR and 27-29 ms on Vulkan
without thinning, versus 18-22 and 23-26 ms with auto. Light sampling and
BSDF evaluation occur before rejection. The shadow dispatch still has
queue costs. Ray counts do not measure lane occupancy or traversal cost.

| Median ms, three full draws | DXR | Vulkan |
|---|---:|---:|
| Rebuilt reference | 5453.48 | 5124.32 |
| Reuse live origin, fold depth into continuation write | 5417.15 | 5122.50 |
| Plus atlas fetch sharing (DXR) or paired wrap coordinates (Vulkan) | 5302.74 | 4960.89 |

Use the combined version. Origin reuse alone is inconclusive. Reordered
queues reload by new pixel ID. The optimization reduces data movement
around indirect queries, not BVH visits or the number of paths.
Separate optimized timestamp runs, median stage totals in ms
(intersection including primary / material including light sampling / shadow):
DXR 1236.33 / 3312.56 / 813.08, Vulkan 1131.59 / 2881.61 / 907.63.
No isolated RT core gain inferred. Runs were grouped, not randomized.
The previous session's OFF times were lower, so recheck across loads.

Linear HDR vs reference build: identical DXR, Vulkan 3400 differing pixels,
RMSE 0.00000950 and max 0.00580931. Paired wrapping is equivalent for
finite in-range tap indices, but shader compilation need not preserve FP32
results bitwise. Exact source of the small differences remains unresolved.
OIDN Standard PNG max channel difference 0 / 1 level. Against stored Cycles
1024 spp HDR, RMSE before and after 0.113807 / 0.113801 respectively by API.
Against Cycles 512 spp OIDN, display MAE 7.5620 / 7.5694 levels after.
One scene and seed, no general speed or cross-engine parity guarantee.
