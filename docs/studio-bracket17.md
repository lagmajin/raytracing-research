# Shadow contribution intervals and finer hair frames

The references in docs/sources.json motivated a new implementation. No external code was imported. This tests three principles together, not a reproduction of the source experiments.

* Discontinuities (319). Matching endpoint values are insufficient evidence to interpolate visibility across thin strands. Retain the full range of possible remaining transmittance. Never infer an interior visibility value from a pair of endpoints.
* Integral bounds (321). For a non-emissive uniform achromatic fiber with transmittance strictly between zero and one, the magnitude of the remaining direct term per channel is bounded by abs(flux) times the product so far. Initially the product is one. Opaque blockers can only reduce it.
* Adaptive evaluation (212). Omit a whole shadow query if the initial interval fits the budget. Otherwise refine by intersection until the remaining interval fits or traversal finishes. During the first samples or near the adaptive convergence boundary, cap the budget by both current FP32 accumulators. This is an adaptation to individual shadow rays, not solar time interpolation.

Bracket and bracket-wide use pre-filter budgets 1e-6 and 1e-4 divided by the sample count and depth for normalized flux. This is a local bound in real arithmetic for this direct additive term only. A change to adaptive sample termination can affect the final image far beyond the local budget. No guarantee for post-processing, a full path, or FP32. The experiment does not reconstruct a density field, assume smooth extinction or reuse shadows between light positions.

## Protocol

MSVC Release, RTX 4070 Ti 621.47. Junkshop normal.rt, 17 WFL sources, 1920x1080, adaptive 12 spp setting, depth 4, seed 42. Six resident frames per process. Median GPU timestamps for frames 2-6 exclude cold setup, grouping, readback and saving. Dedicated WDDM process peak includes setup, polled about every 10 ms. Linear final PFM before display conversion, no denoiser. Compare within API. Diagnostics run separately with counters in a separate plane, not timed. Counts are shadow queries and candidate callbacks, not RT core node visits. The 16-direction control isolates geometric subdivision from the radiometric tests.

## Reproduce

~~~powershell
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/bracket17d resident selected oriented8 bracket bracket-wide oriented16 fine-bracket fine-bracket-wide oriented8 reference-count bracket-count wide-count fine-reference-count fine-bracket-count fine-wide-count
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/bracket17b resident selected leaf4096 oriented8 oriented16 oriented16 oriented8 leaf4096 selected --calibrate
~~~

The initial partial launch was discarded. The harness expected the composite test name fine-bracket in the studio_local log instead of the actual shader name bracket. The corrected check verifies the configured shader name and all rotated instances. Both baselines and all variants were rerun. [Timings](measurements/bracket17.csv) and [counters](measurements/bracket17-counts.csv).

## D. Screening with 16 directions

| API | Shadow mode | ms | Queries | Candidates | Max absolute RGB error | RMSE |
|---|---|---:|---:|---:|---:|---:|
| DXR | Stable |113.45|152236584|205553243|0|0|
| DXR | Bracket |113.03|151666736|205513143|5.96e-8|1.40e-10|
| DXR | Wide |111.98|151345396|192839156|2.93e-4|2.39e-7|
| Vulkan | Original |125.59|152232392|211365660|0|0|
| Vulkan | Bracket |126.43|151662768|205178393|5.96e-8|1.51e-10|
| Vulkan | Wide |125.96|151341227|192508966|6.67e-4|4.13e-7|

These are single launches, not evidence for adopting either interval budget. Keep both opt-in via --fiber-shadow bracket or bracket-wide. Strict skips 569848 / 569624 issued queries vs reference. The wider budget even changes total attempted queries by a few samples, consistent with adaptive feedback. On DXR the reference counter now includes the production stable cutoff, unlike the prior software OBB diagnostic. Compare only within this run. Vulkan 8-direction screening varied from 202.02 to 149.48 ms. No cause assigned.

## B. Layout confirmation

Vulkan B (two launches per variant, mean of launch medians) went from 156.56 ms to 138.09 ms with 8 vs 16 directions. Peak 1425.35 to 1433.94 MiB, candidates 353509234 to 211365660. The local selector chose oriented16.

DXR B went from 159.02 to 123.93 ms including a load transition. One 16-direction launch ranged from 164.15 to 108.71 ms after warmup. Auto retained oriented8. DXR-only C repeated B with the two layouts exchanged (selected leaf4096 oriented16 oriented8 oriented8 oriented16 leaf4096 selected --calibrate). Mean of both launches including one 8-direction transition was 137.64 to 120.66 ms. Peak 1016.05 to 1017.91 MiB, candidates 344598117 to 205553243. Auto selected oriented16 against the existing 4096 baseline. Only one quiet 8-direction launch in C, so the comparison between layouts has limited precision.

Both APIs kept identical final linear RGB and identical query counts for geometry alone. These local profiles do not force 16 directions on unmeasured scenes. No cold-start win claimed. No new directly related issue or sub-study detected at the boundary (main #138, sub #22, subsequent sub change concerned matrix multiplication).
