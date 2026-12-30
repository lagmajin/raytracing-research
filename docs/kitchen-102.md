# Kitchen · visibility-guided #106 and CPU probes #102–100

[Raw results](kitchen-102.json) · [distance-only method](kitchen-106.md)

## #106 GPU test

A CPU pilot uses the Kitchen diagnostic camera lattice at 160×90, a binary BVH and the OBJ triangles treated as opaque. For 14,222 primary points in front of lamp295, test its four inset UV corners (0.15/0.85), 56,888 shadow queries total. Bin receivers in 4×4 world x/z cells relative to the lamp origin. Store four 8-bit estimates per cell, round(255 (visible+2)/(total+4)). The 64-byte logical table is embedded at compile time. Cell records in JSON are packed word, count, four visible counts. CPU load and build took 1819.19 ms and probing 195.705 ms in a separate process. No GPU transfer or shader compilation cost included in the draw results. Rebuild for new geometry, transform or lighting. The camera and emitter identification by axis size are Kitchen-specific.

Multiply the four inverse-square corner weights by (byte+16) before normalization and the 20% uniform mixture. Visibility-only uses (byte+16) alone on the main light and uniform sampling on other lights. Both directions of MIS query the same receiver cell. A false occlusion prediction never removes support or replaces actual shadow tests. This proxy omits transmission, can miss fine blockers and is trained on primary points even when reused on secondary paths.

Windows Release, RTX 4070 Ti 621.47, 1920×1080, depth 4, two walks, #109 balance MIS (DXR two first-vertex draws, Vulkan four per lamp). Same resident session per seed and API, five warmups per slot and eight alternating blocks of eight timed GPU draws. Median of per-seed P50/P95 times. Signed linear RGB MSE vs #124 seed 307 32 walks (Vulkan 64 area samples). DXR seeds 42,113,151. Vulkan adds 233,349,457. JSON delta compares to slot 1. No claim of identical work across APIs.

| Backend / slot order | P50 ms | P95 ms | Mean MSE | Median MSE | Peak error |
|---|---:|---:|---:|---:|---:|
| DXR uniform |8.471|8.965|.341485|.341932|44.98|
| Distance |9.288|9.793|.339749|.339942|35.64|
| Distance × visibility |9.395|9.927|.332798|.333263|32.55|
| Visibility only |9.218|9.850|.336585|.337143|49.43|
| Vulkan uniform |7.197|7.921|.360102|.266142|973.64|
| Distance |7.399|8.007|.318397|.280951|693.82|
| Distance × visibility |7.455|8.075|.317426|.285274|684.39|
| Visibility only |7.419|8.019|.337557|.268492|823.35|

DXR combined reduces mean MSE 2.05% vs distance, at 1.15% extra time. Keep as a quality experiment only. Vulkan combined saves 0.31% mean error vs distance but increases median error and time. Reject for defaults. Both are slower than uniform even with free preparation. No evidence for equal-quality speedup.

## CPU feasibility

* #102. Common four-way prefixes for orders 1–8 in a unit slab with albedo .9. Two conditional flight and two HG cosine midpoints per order, a single order-dependent azimuth. Score escape on either side. Check angular HG moments through degree four and order eight separately. TT core entry proxies from unfolding SVDs at relative tolerance .001 per split, separate → summed: g=.3 13960 → 1332, g=.9 1300 → 52. These are storage estimates, not compressed renders. Before compression, order sums .46865 and .53510 disagree with independent 200k-walk estimates .49035 ± .00088 and .52730 ± .00092 (one standard error). Additional order >8 contributions .00378 and .00120. Reject this coarse quadrature. Neither full azimuth nor spatially resolved SSS is validated.
* #101. Nested trapezoid differences with cached nodes and a downward-closed frontier. Pick absolute surplus per added node after forcing root expansion. Smooth separable lobe needs 68 vs isotropic level-five 385 evaluations for absolute error below 1e−10. The adaptive version misses a width .004 slit completely after eight evaluations (true integral .006). 64-point midpoint misses too. Scrambled Sobol 32 replicates at 64 points give slit RMSE .01126. No production stopping criterion.
* #100. Six positive axis directions preserve normalized degree-two moments to 2.8e−17. Equal-weight greedy spherical kernel selection reaches the same axis rule on this grid. For a pole-aligned clamped cosine to power 256 the rule gives .16667 vs .002067 on the 994-point reference and .001946 analytically. Do not use this compression for narrow highlights.

## Reproduce from root

~~~powershell
$e='experiments/renderer-performance'
clang++ -std=c++20 -O3 "$e/occlusion106.cpp" -o out/occlusion106.exe
out/occlusion106.exe out/interiors/kitchen/kitchen.rt > out/table106.txt
python "$e/variance124.py" out/variance124 # if missing
python "$e/screen114.py" out/vis106 --visibility out/table106.txt
python "$e/screen114.py" out/vischeck106 --visibility out/table106.txt --rosen-check --api vulkan
clang++ -std=c++20 -O3 "$e/orders102.cpp" -o out/orders102.exe
out/orders102.exe out/orders102.bin
python "$e/orders102.py" out/orders102.bin # NumPy and SciPy
~~~

Sub1 main remained 286f7942. Outstanding changes since the older recorded revision remain unreviewed.
