# Sparse within-draw GI pilots

Follow-up to [dense and thin histories](skip-gi.md). Read the
[EARS paper](https://graphics.cg.uni-saarland.de/publications/rath-sig2022.html)
and [authors' overview](https://github.com/iRath96/ears/tree/4bf4049e00d512f7c92af7cd2ba0267db7b24440)
(GPL-3.0), alongside the [RTXDI GI design](https://github.com/NVIDIA-RTX/RTXDI/blob/fdbd9b36dc55827b67a03f926e78cfad9b1c1c57/Doc/RestirGI.md)
(NVIDIA RTX SDKs license). Independent implementation. No external code
copied or executed. We test cost-sensitive roulette on a suffix residual,
without EARS training, splitting or RTXDI spatial/temporal reconnection.
Project #97 and sub1 #22 unchanged. The latest sub1 commit 654c8c0
covers Strassen matrix multiplication, outside this experiment.

## Algorithm and limits

One 64-pixel linear group per tile. After the first pilot of each four,
reject fewer than 16 valid guides. Each quartet nominates its darkest
valid pilot, with ties going to the first. A packed owner map, validity
mask and target bounce remain immutable through subsequent dispatches.
No cross-pixel radiance transfer. All tiles have fixed capacity, even
when rejected. This bounds scratch and avoids allocator contention but
still costs 16 clears and a serial tile reduction per group.

* tiles collects samples two and three using the thin estimator's packed
  prefix, primitive check and FP16 weighted RGB reservoir. A stable,
  nonblack estimate C can replace the fourth diffuse continuation. Biased.
* residual adds a coin B with survival q=0.625. Accumulate C(1-B/q)
  and scale only the new continuation throughput by B/q. The pending
  direct shadow is untouched. For fixed suffix X and C, independent B
  gives expectation X and conditional variance (1/q-1)(X-C)^2 per channel.
  This identity does not certify the full adaptive renderer. Hash
  independence, finite precision, nonlinear stopping and signed samples
  matter. A poor predictor can increase variance.
* autogi delays reuse to the second surface with q=0.875 when at least
  three depths are available and fewer than 56 valid guides or a score
  range above 0.04 suggest a mixed tile. Score is 1/(1+abs(Y)/4) for
  unnormalized first-pilot luminance Y. The second surface must match
  primitive ID across both observations and the current hit. This is a
  heuristic, with no visibility certificate or measured cost model.
  The coverage-only control omits the score range test.

## Reproduction

RTX 4070 Ti 621.47, Windows Release, 1920x1080 local adaptive
Wavefront, depth 4, seed 42. Same first-party scene exports and
[fixed references](skip-gi.md) as before. No extra Studio material
extensions or indirect filter. Kitchen uses GPU workload timestamps
in separate processes. Junkshop (normal.rt) uses the median of seven
resident trace frames after two warmups per launch. Excludes startup,
output and diagnostic passes. Two launches in opposite orders.
Linear RGB RMSE against same-backend 32 spp cap with overlapping seeds.
Each first 4 spp baseline must match its stored control exactly.
Ray counts come from separate instrumented builds.

~~~powershell
python tools/bench_path_study.py --build-only --coverage-only
python tools/bench_skip_gi.py --variant autogi --ablate --out out/tile-final
python tools/bench_path_study.py --build-only
python tools/bench_skip_gi.py --variant autogi --out out/tile-contrast
~~~

Select with tools/render.py --path-study tiles, residual or autogi
after building the sidecars. Static offline beauty only. At full HD the
additional requested GPU storage is 32,400 x 17 x 16 = 8,812,800 bytes
(8.40 MiB), down 73.44% from thin and 91.15% from three planes. This
is buffer accounting, not a measurement of driver residency. Diagnostics
add a separate full float4 plane.

## Results

GPU ms by launch, error against reference, largest absolute channel change vs 4 spp base.

| API / scene | mode | ms A | ms B | RMSE | peak change |
|---|---|---:|---:|---:|---:|
| dxr-kitchen | base | 74.966 | 59.646 | 0.30594448 | 0.00000 |
| dxr-kitchen | tiles | 71.333 | 57.686 | 0.30603258 | 7.41098 |
| dxr-kitchen | residual | 60.535 | 60.856 | 0.30595456 | 1.56867 |
| dxr-kitchen | coverage | 61.393 | 61.491 | 0.30595456 | 1.56867 |
| dxr-normal | base | 132.899 | 138.512 | 0.11180261 | 0.00000 |
| dxr-normal | tiles | 143.828 | 134.810 | 0.11180594 | 0.34249 |
| dxr-normal | residual | 138.613 | 136.863 | 0.11180509 | 0.34249 |
| dxr-normal | coverage | 137.629 | 139.201 | 0.11180509 | 0.34249 |
| vulkan-kitchen | base | 244.406 | 239.591 | 0.29980251 | 0.00000 |
| vulkan-kitchen | tiles | 238.823 | 250.626 | 0.29988732 | 7.41090 |
| vulkan-kitchen | residual | 252.526 | 226.893 | 0.29982371 | 5.26776 |
| vulkan-kitchen | coverage | 231.219 | 237.262 | 0.29982371 | 5.26776 |
| vulkan-normal | base | 104.281 | 111.939 | 0.11179973 | 0.00000 |
| vulkan-normal | tiles | 111.190 | 110.837 | 0.11180306 | 0.34254 |
| vulkan-normal | residual | 105.861 | 110.913 | 0.11180221 | 0.34254 |
| vulkan-normal | coverage | 103.724 | 105.049 | 0.11180221 | 0.34254 |
| dxr-kitchen | base repeat | 65.818 | 64.080 | 0.30594448 | 0.00000 |
| dxr-kitchen | contrast | 62.581 | 58.565 | 0.30594461 | 0.25707 |
| dxr-normal | base repeat | 139.760 | 136.263 | 0.11180261 | 0.00000 |
| dxr-normal | contrast | 138.576 | 136.605 | 0.11180262 | 0.04404 |
| vulkan-kitchen | base repeat | 233.733 | 228.974 | 0.29980251 | 0.00000 |
| vulkan-kitchen | contrast | 222.507 | 246.030 | 0.29980299 | 0.53367 |
| vulkan-normal | base repeat | 109.816 | 107.320 | 0.11179973 | 0.00000 |
| vulkan-normal | contrast | 100.801 | 107.969 | 0.11179974 | 0.04404 |

All repeats within each pair matched their respective first images bit for bit. normal = Junkshop. tile-final = coverage, tile-contrast = contrast.

| API / scene | run | secondary base | saved | shadow base | saved |
|---|---|---:|---:|---:|---:|
| dxr-kitchen | tile-final | 23149787 | 20088 | 14332807 | 10485 |
| dxr-normal | tile-final | 15013039 | 261 | 13561625 | 155 |
| vulkan-kitchen | tile-final | 23149738 | 20089 | 14334282 | 10490 |
| vulkan-normal | tile-final | 15013045 | 260 | 13561820 | 155 |
| dxr-kitchen | tile-contrast | 23149787 | 832 | 14332807 | 433 |
| dxr-normal | tile-contrast | 15013039 | 39 | 13561625 | 23 |
| vulkan-kitchen | tile-contrast | 23149738 | 876 | 14334282 | 461 |
| vulkan-normal | tile-contrast | 15013045 | 39 | 13561820 | 23 |

## Decision

Four further alternating DXR Kitchen launches per mode (same contrast
build) gave base 60.2972, 60.4058, 63.9601, 72.6047 ms and contrast
62.6381, 59.5466, 62.4957, 59.9583 ms. Across six pairs the median
fell from 64.020 to 61.227 ms (5/6 wins). Only 832 secondary rays were
saved. This cannot explain the magnitude by itself. Compiler layout,
clock drift and competition are uncontrolled. Keep autogi selectable
as the lower-memory DXR experiment. Keep Vulkan opt-in too, with no
repeatable Kitchen speed win. Both Junkshop comparisons changed sign.
No production default changes. Contrast reduced local excursions at
the expense of almost all skip opportunities. No test of motion, other
seeds or equal-time convergence. The reduced allocation applies against
prior reservoir modes only. Base needs no such allocation.
