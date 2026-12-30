# Kitchen · luminance-guided image-space roulette and #111–109

[Previous fixed probability test](kitchen-114.md) · [Per-seed data](kitchen-111.json)

## Protocol

RTX 4070 Ti 621.47, Release, full HD, Kitchen, depth 4, DXR two walks, Vulkan full-ray MIS four area samples and two indirect walks. Same resident shader harness as #114. Seed 307 separate 32-walk reference (64 Vulkan area samples). Linear signed RGB MSE before display. Each slot has five warmups and eight alternating blocks of eight draws. Compare within sweep and API. The table uses median of seed medians and arithmetic mean MSE for 42, 113, 151. Raw GPU percentiles are P50/95/99 in ms. Delta compares with slot 1. No CPU startup, compilation, scene load or readback in draw times.

* Online. Randomly orient horizontal pairs in an 8×8 group. Trace anchors first. Reduce maximum absolute luma differences to the next anchor horizontally and vertically across the group. At scale s the second member survives with p=1/2 below or at .003s, 3/4 up to .01s and 1 above. Any anchor brighter than 1 forces full evaluation. Use paired random seeds for both this test and its fixed control. Unlike fixed roulette, two sequential trace sites and shared barriers are in the timed draw. A hidden bright target can still escape detection.
* Static. Use the existing #124 seed 19 last slot PFM, independent of all evaluation and reference seeds. Rank 64×64 blocks by maximum horizontal luminance difference. Freeze one bit per block into 17 shader constants. Only the lowest quartile or half gets p=1/2. Other blocks retain ordinary independent pixel seeds and full evaluation. The static mask requires a new pilot and compilation after scene or pose changes. Its timings are optimistic for one-off rendering.
* Both use A + I(B−A)/p for a target B with anchor A and survival indicator I. Conditional expectation equals B if the ticket is independent given the pilot and samples. Hash independence is assumed, not established by these images. Signed negative channels must be retained. Neither experiment implements the full ISRR paper. Use only the single-frame beauty harness.

## CPU probes in descending issue order

**#111**. Train on 7,200 of the #114 primary rays. Remove a non-root binary internal test if at least eight visits and the estimated two extra child tests on a miss cost less than one parent test on average. Never remove consecutive levels. Preorder escape indices preserve leaf order. 524,287 → 522,402 nodes. Training and emission took 62.30 ms including test vector assembly. Six alternating timed runs of the remaining 50,400 rays give median 94.680 → 88.770 ms, with individual regressions. All distances match exactly. This is a restricted contraction heuristic for the CPU probe. Keep optional pending comparison against production BVH8, diffuse and shadow rays. No inference about hardware BVH.

**#110 and #109**. Evaluate the four actual Kitchen lamp quads at three hypothetical upward diffuse probes without walls, occluders or indirect illumination. Nearest two-sided lamp over 65,536 equal-area hemisphere directions. Compute exact variance on that discrete grid for independent balance-MIS samples. Check the expected sum against the discrete cosine integral. The tested proposals are normalized lamp radiance and cosine. With compensation subtract mean radiance and clamp at zero before normalization. At least one cosine draw retains support.

| Probe | 4+4 | 4+4 compensated | 7 light + 1 cosine |
|---|---:|---:|---:|
| (0,0,0) | .007064 | .007064 | .003001 |
| (−1,0,−1) | .015690 | .015742 | .005640 |
| (1,0,−2) | .032320 | .032289 | .008124 |

Compensation is inconsistent. Searching all positive integer allocations of eight samples prefers 7+1 everywhere in this limited model. This isolates the allocation question. MARS fixed-point updates, stochastic splitting, unequal cost, occlusion and GPU integration remain open. No default change from these probes.

## Reproduction

~~~powershell
$e='experiments/renderer-performance'
python "$e/variance124.py" out/variance124 # only if missing
python "$e/screen114.py" out/gradient111 --gradient
python "$e/screen114.py" out/pilot111 --pilot
clang++ -std=c++20 -O3 "$e/contract111.cpp" -o out/contract111.exe
out/contract111.exe out/interiors/kitchen/kitchen.rt
python "$e/allocate110.py"
~~~

Sub1 remained at 286f7942. The older tracked revision has outstanding changes, so the source marker stays unchanged.

## GPU results in JSON slot order

| Sweep | DXR ms | MSE | Vulkan ms | MSE |
|---|---:|---:|---:|---:|
| Online full |8.8883|.389683|7.6250|.291265|
| Fixed paired |7.8075|.631945|6.9517|.875405|
| Scale 5 |21.9597|.391179|14.7800|.465663|
| Scale 25 |22.1174|.391249|14.5238|.465860|
| Static full |8.7977|.389683|7.6331|.291265|
| Fixed independent |7.9457|.909966|7.1434|.727075|
| Quietest 25% |8.3640|.396664|7.4724|.298689|
| Quietest 50% |8.2852|.432569|7.3299|.339909|

Reject online for both. Vulkan seed 42 retains peak error 922.69 even at scale 5. The online test also changes the RNG pairing versus full. The static quarter mask saves about 6.25% of camera evaluations in expectation. DXR draw median improves 4.93%, MSE rises 1.79%, their product falls about 3.2%. Retain static DXR slot 2 as an opt-in research preset only. Vulkan improves 2.11% with MSE up 2.55%, so keep full. No equal-quality win demonstrated. Up to 46,253 DXR pixels in this preset have a negative channel. Pilot PFM read and mask computation cost 69.76 / 64.16 ms (DXR / Vulkan). Even with a free pilot and shader compilation this needs about 161 / 400 draws to amortize. No cold-start adoption. JSON contract rows start with node counts and setup ms followed by variant (0 baseline, 1 contracted) and ms.
