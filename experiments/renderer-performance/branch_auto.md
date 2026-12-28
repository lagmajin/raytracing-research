# #85 — Per-scene CPU BVH8 selection

Use --single8 --bvh-lean --bvh-branch-auto --tile 16. This opt-in mode
chooses between --interval8 and [--bvh-branch-mask](branch85.md) once per
loaded static scene, never by filename. The ordinary default stays unchanged.
It is intended for repeated full-frame rendering. It excludes paired BVH
comparisons, motion, regions, edge pilots, paired camera sampling, spectral
snapshots and variable per-pixel budgets.

The renderer builds the candidate slabs, then samples deterministic tiles
from strata spanning the frame. It targets 24,576 pixels or one eighth of
the tiles, whichever is smaller, with a one-tile minimum for oversized
rows. If there are fewer candidate tiles than workers or no slabs, use
SIMD directly. Each probe uses 1 spp even for longer final renders.
It uses the same worker pool and a separate simple schedule, not a model
of every production scheduling policy.

Warm up each path. Compare four pairs in AB, BA, BA, AB order, including
worker synchronization. Check each RGB sample against the first probe
outside the timed region. Require identical values, at least three wins
and median masked/SIMD time ratio below 0.97 to keep the mask. Otherwise
release the side array. Re-render the full image with independent per-pixel
RNG reset and reset frame counters. No pilot samples are blended into it.
The decision is retained across resident frames but not across processes.
Thread scheduling, caches and clock changes can change the decision.

JSON: branch_auto records the requested mode, branch_mask gives the final decision,
branch_probe_tiles=0 means no calibration. branch_probe_equal, branch_probe_wins
and branch_probe_ratio record the checks. branch_build_ms is part of
custom_build_ms. branch_probe_ms includes warmups, comparisons and cleanup.
Both are excluded from resident_ms. Avoid counting setup twice.

## Reproduction

MSVC x64 Release on i7-13700KF. From a developer prompt with the same
rooms as the [branch benchmark](branch85.md):

~~~text
cl /O2 /EHsc /std:c++17 experiments/renderer-performance/branch_auto_test.cpp /Foout/auto.obj /Feout/auto.exe
out/auto.exe
python experiments/renderer-performance/branch85.py out/ser-config/Release/rt_render.exe --auto --repeat 7
~~~

1920×1080, 1 spp, seed 42, depth 4, 16 workers, 16×16 tiles. Run base,
SIMD, mask, auto, then reverse. Each process measures seven warmed frames.
Medians over 14 samples per mode. Base is the four-lane double box test.
No GPU, moving geometry or Mitsuba comparison.

## Results

| Room | Base ms | SIMD ms | Mask ms | Auto ms | Auto vs base time | Mean mask build + probe ms |
|---|---:|---:|---:|---:|---:|---:|
| Bathroom |570.40|530.25|598.80|556.02|−2.52%|16.28 + 69.78|
| Kitchen |535.48|529.81|487.49|481.13|−10.15%|43.52 + 58.66|

96 tiles per probe. Bathroom selected SIMD twice (ratios 1.135, 1.129).
Kitchen selected the mask (0.921) then SIMD (1.004). All probes agreed
on color. All eight saved PFMs per room matched the SHA-256 hashes in
branch85.md. Each auto run recorded 2,073,600 primary rays. SIMD selections
kept zero slab bytes.

The selected path is the same kernel as its manual equivalent. Variation
among processes is material: Bathroom auto was 4.86% slower than manual
SIMD despite selecting it. The Kitchen median below both manual modes
is not evidence that auto can outperform the best fixed choice. With
only two launches per mode, these are observations, not a stable ranking.

Adding only the measured mean extra setup to a resident median estimates
642.08 and 583.31 ms for one frame, excluding common loading/build costs.
The same model estimates break-even against base around 6 and 2 frames
respectively. That estimate does not apply against manual SIMD.
