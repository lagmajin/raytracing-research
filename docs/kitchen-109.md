# Kitchen · #109 constrained MARS and phase-space probes

[Raw data](kitchen-109.json) · [previous discrete pilot](kitchen-111.md) · [Meyer et al., equation 2](https://graphics.cg.uni-saarland.de/papers/meyer-2024-sigasia-mars.pdf)

## Scope

Freeze the BSDF continuation count and allocate integer primary next-event estimation (NEE) samples globally. This implements the splitting branch of MARS for one technique. Spatial learning, sub-unit roulette, separate technique queues, guide learning and the EARS comparison are open. The earlier 7+1 result for a discrete light-only calculation is not used.

* DXR draws n emitters/points per first vertex per walk, averages contributions and uses n times the proposal density for both NEE and the next emitter hit. Extra samples use a separate random stream, and the continuation resumes after the first triple. Use the ordinary Kitchen beauty pipeline without RIS, AOVs, volume, light linking or alternate path strategies.
* Vulkan uses n samples per primary area light in the existing stratified loop. The same primaryBudget enters the emitter-hit MIS calculation. Keep the configured area count at four to avoid centroid lighting even when n=1. Both paths preserve secondary budgets. The APIs have different sample units.
* The comparison includes ordinary power MIS at the original count, then balance MIS at n=1,2,4 in slot order. The equal-count control separates the weighting change. No #124 factor is applied.
* Seeds 19 and 71 estimate variance by half the mean squared difference and cost by mean GPU median. Fit V=a+b/n and C=c+dn. Iterate beta ← sqrt(C b / (d V)) clipped to [1,4] and round to the nearest supported count in log space. This is a global proxy because changing MIS weights also changes the per-technique moments. If a coefficient is nonpositive, require a measured time win on each pilot and minimize measured variance × time. Require at least 1% pilot product gain in either case. The nonmonotone fallback was added after observing Vulkan timing, so treat these as exploratory results. Selection reads only pilot rows. Seed 233 checks the chosen binary separately.
* Windows Release, RTX 4070 Ti 621.47, Kitchen 1920×1080, triangle queries, depth 4, two walks, four configured Vulkan area samples. Five warmups per slot and eight alternating blocks of eight resident draws per seed. Timing excludes startup, compilation and readback. Report median of P50 and P95 across seeds 42, 113, 151 and mean signed-linear RGB MSE vs independent #124 seed 307 (32 walks, 64 Vulkan area samples). JSON delta compares to slot 1. The pilot uses 552 timed/warmup draws plus eight image saves, so reuse its results only for matching scene, camera, settings, driver and GPU. Do not run training on every launch.

## #108 to #106

Numerical probes only, separate from the Kitchen GPU timings. Numerical ranks are SVD ranks of each TT unfolding at relative Frobenius tolerance 0.001, ordered x,y,p,q. No TT runtime or compression speed claim.

* #108. Fixed unfolded planar paths of length 1, 2, 4 with an optional unit glass layer (index 1.5). Check Snell and the air displacement. Map component ranks stay at most 2, while the middle rank of the patterned radiance reaches 30. Curved interfaces, variable branches, Fresnel throughput and visibility are untested.
* #107. Exact integer unit shear with explicit aperture and padded support, checked by reversing the indexing and conserving the sum. The middle rank stays 49 even at a single depth. First rank rises from 12 to 16 and to 18 with a depth edge. Avoid adoption based solely on texture alignment.
* #106. A 64² synthetic partly blocked emitter, rank-four square-root fit, squared guide plus 5% uniform. Conditional inverse CDF on a frozen discrete grid reduces exact variance from .051917 to .000744 (marginals .014223), but weighted rank rises from 37 to 40. Check expected sums and 100,000 independent draws. This is a sampling candidate only. No continuous path-space or HG result.

## Reproduction

~~~powershell
$e='experiments/renderer-performance'
python "$e/variance124.py" out/variance124 # only if missing
python "$e/screen114.py" out/mars109 --mars
python "$e/mars109.py" out/mars109 dxr
python "$e/mars109.py" out/mars109 vulkan
python "$e/phase108.py"
~~~

Sub1 stayed at 286f7942 during this batch. The older tracked revision has outstanding changes. No source marker advanced.

## Held-out measurements

| Backend and draw count | GPU P50 ms | P95 ms | MSE | Largest absolute error |
|---|---:|---:|---:|---:|
| DXR power 1 |8.602|9.397|.389683|49.56|
| DXR balance 1 |8.622|9.387|.374099|74.90|
| DXR balance 2 |8.530|9.643|.341485|44.98|
| DXR balance 4 |9.654|10.560|.314820|35.29|
| Vulkan power 4 |7.642|8.727|.291265|464.53|
| Vulkan balance 1 |8.236|9.144|.319778|464.39|
| Vulkan balance 2 |6.801|7.563|.298731|464.54|
| Vulkan balance 4 |7.599|8.319|.286720|464.53|

DXR beta 2.68 rounds to two. Favor this opt-in for error reduction (12.37% lower MSE, P95 up 2.6%). Vulkan had a negative fitted cost slope and an extreme seed 19 residual (peak 2795). Unconstrained pilot product picked two, which cut median time by 11% but increased MSE by 2.56%. After observing this, added a pilot variance guard to both APIs. Reject any increase vs baseline, then pick the best measured eligible product for nonmonotone costs. Vulkan selects four. This Vulkan gain comes from balance weighting at unchanged count. Guard design saw evaluation results, so independent replication is needed. No universal defaults or significant speedup claimed. The separate seed 233 run tests loading and rendering with a single shader, not a paired speed measurement.
