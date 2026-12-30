# Kitchen — separate backend decisions for #124, #123 and #122

See [per-seed and motion results](kitchen-124.json) and [earlier retries of #130, #129 and #125](kitchen-retry130.md). RTX 4070 Ti, driver 621.47, Windows Release resident renderers, 1920×1080, depth four, triangle queries. DXR uses two walks, Vulkan four area samples and two indirect walks. Compare variants within each API. Timings exclude image output and loading. No claim of matched cost between APIs. Sub1 286f7942 and the latest issue list were unchanged. No new source revision was used.

## #124 Variance-aware MIS

[Grittmann et al.](https://graphics.cg.uni-saarland.de/papers/grittmann-2019-sigasia-var-aware-mis.pdf) equations 7–8. CPU check integrates x² on [0,1] with uniform PDFs, one stratified technique and one independent technique. Both have second moment 1/5. Frozen factors estimated with 4096 pilot replicates, 100000 evaluation replicates. For 1, 4 and 16 samples per technique the balance → corrected MSEs were 0.044534 → 0.044534, 0.005973 → 0.001595 and 0.001400 → 0.00002666. This is an analytic test case, not a path tracer speedup.

The GPU experiment uses a restricted variant. Multiply the NEE density by 1, 2 or 4 on both sides of balance MIS. Choose by minimum full-image variance from the squared difference of independent pilots 19 and 71 divided by two. No per-path factor estimation, BPT or variance textures. The multiplier is fixed before evaluation. Both pilots chose 1, i.e. existing balance. Total harness setup through pilots including reference, compile and I/O took 36.7 s DXR and 32.9 s Vulkan. No new GPU table. Peak VRAM was not sampled.

Mean over seeds 42, 113 and 151. Linear RGB error against a separate 32-walk power reference (seed 307, Vulkan 64 area samples). Each GPU median covers 48 draws in alternating order. JSON rows follow table order per backend, fields are MSE, signed mean error, peak absolute error, GPU P50/P95/P99 ms.

|API|method|MSE|GPU median ms|mean MSE × ms|
|---|---|---:|---:|---:|
|DXR|power|0.38968|8.340|3.250|
|DXR|balance|0.37410|8.363|3.129|
|DXR|2|0.40528|8.293|3.361|
|DXR|4|0.49074|8.287|4.067|
|Vulkan|power|0.29126|7.347|2.139|
|Vulkan|balance|0.28672|7.235|2.071|
|Vulkan|2|0.30622|7.183|2.196|
|Vulkan|4|0.34552|7.294|2.529|

Reject larger factors here. Vulkan balance lost on the reverse-slot seed 151 retest (7.523 vs 7.374 ms, P95 11.242 vs 8.807). Keep existing MIS defaults. Large outliers and a noisy reference limit inference. Equal-time and matched-quality runs remain open.

## Vulkan workgroup order

Retested existing strip traversal in the Kitchen interactive triangle path. Four fixed poses matched exactly for all widths. 8 rotating blocks × 32 moving frames per variant. Width 32 won the paired gate twice. GPU median 7.005 → 6.858 ms, then 6.822 → 6.727 ms with reversed slots. Combining with balance changed pixels and took 6.918 ms, so keep power. Only the Vulkan Kitchen motion triangle profile now offers width 32 to its runtime selector. The selector can retain baseline. With switching included the two baseline trial medians were 6.794 and 6.819 ms vs automatic 6.785 and 6.797 ms. Four audits each, only 32 and 96 of 256 frames used strips. No reliable 2% end-to-end gain. DXR has its own exact-output offline selection described in the earlier report.

## #123 and #122 CPU grid experiment

Kitchen-specific parser for identity-transformed OBJ meshes and quad lights. i7-13700KF, clang++ -O3 C++20, single thread. 1,443,517 triangles. Three-axis DDA over contiguous offsets and primitive IDs. Split dense cells into 4³ subgrids. 57,600 diagnostic camera rays, five sweeps averaged, no shading. All four depth arrays matched, including 32 rays checked against brute force. This finite check does not certify boundary handling on arbitrary inputs.

|root|split above|children|index bytes|build ms|trace ms|
|---|---:|---:|---:|---:|---:|
|32³|off|0|6509552|38.20|431.45|
|128³|off|0|18034920|41.74|114.65|
|32³|128|553|8072388|80.91|60.30|
|32³|512|381|7864276|66.52|69.02|

Index bytes count populated 32-bit entries only, excluding capacities, metadata, geometry and temporary arrays. The faster traversal costs extra build time. No GPU grid, BLAS replacement, animated rebuild or software BVH comparison yet. #121 and older proposals remain untested in this series.

## Reproduction

From the repository root with Kitchen assets, resident binaries, DXC, glslangValidator, clang++, Python, NumPy, psutil and Pillow. Use fresh output directories. Reverse test reuses the last Vulkan binaries from the variance test.

~~~powershell
$e='experiments/renderer-performance'
clang++ -O2 "$e/variance124.cpp" -o out/var124.exe
out/var124.exe
clang++ -std=c++20 -O3 "$e/grid123.cpp" -o out/grid123.exe
out/grid123.exe out/interiors/kitchen/kitchen.rt
python "$e/variance124.py" out/variance124
python "$e/reverse124.py" out/variance124
python "$e/resident_retry130.py" out/strip124 --vk-strips
python "$e/resident_retry130.py" out/combo124 --vk-combined
python "$e/mis_live130.py" out/vklive124 --api vulkan --triangles --motion --verify
~~~
