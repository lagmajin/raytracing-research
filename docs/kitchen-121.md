# Kitchen trials, issues 121–118 and GPU grid follow-up

[Measurements](kitchen-121.json) on Windows, RTX 4070 Ti 621.47, i7-13700KF. Issue-inspired partial experiments. Sub1 main 286f7942 unchanged at both checks. No new upstream results imported. [Previous tests](kitchen-124.md).

## #121, #119, #118 — finite light path experiment

The C++ harness uses the actual Kitchen occluders, four rectangular emitters and 16 synthetic omnidirectional probes. It tabulates visibility and projected solid-angle contributions for 16×16 points per lamp and probe. Two-sided emission for this diagnostic. 2,370 of 16,384 paths contributed. Summing the table defines exact discrete truth. MSE is over probe integrals, not image pixels. Each of 1,024 repetitions budgets 1,024 table queries. Precomputation is shared and is not a speedup.

|Estimator|MSE|Signed mean error|Acceptance|
|---|---:|---:|---:|
|#121 MH, 10% global|2.14658|−0.00104|53.46%|
|#121 MH, 50% global|1.47031|−0.00282|33.99%|
|Uniform per probe|0.45074|0.00764|—|
|#119 50% guide|0.19008|−0.00232|—|
|#119 90% guide|0.09642|0.00210|—|

MH draws 256 uniform bootstrap paths for normalization and weighted initialization then records 768 states, including repeats. Symmetric local moves on the wrapped path index. More global jumps reduced error despite lower acceptance. The uniform comparison stratifies probes, MH does not. No production MLT, indirect mutation, GPU chains or caustic validation.

The guide fits four categorical probabilities from 16 pilot evaluations per probe and weights 48 fresh samples by their actual mixture PDF. Empty pilots fall back to uniform. The 90% guide reduces MSE 78.6% here. No per-pixel directional fit, temporal reuse, or GPU adoption inferred.

For #118 one of four fluxes changes every 32 draws. Flat and binary two-level power sampling matched on a million draws. Flat 1.469 ms vs tree 1.816 ms, single CPU trial. Keep flat here. Larger populations, spatial bounds, geometry changes and GPU updates remain open.

## #120 — opt-in focus preview in the resident DXR and Vulkan renderers

Same 1920×1080 raster and depth 4. Radius 0.30 in normalized image coordinates, vertical center 0.5. DXR outside uses 1 instead of 2 walks. Vulkan outside halves the primary area budget from 4 to 2 and preserves 2 indirect walks. Reverse MIS uses the same budget. This is a sampling variant, not a low-resolution compositor. No eye tracking or temporal reconstruction.

|API|mode|mean of GPU medians ms|linear RGB MSE|
|---|---|---:|---:|
|DXR|full|8.428|0.38976|
|DXR|center focus|5.380|0.59314|
|Vulkan|full|7.199|0.26507|
|Vulkan|center focus|6.693|0.27041|

Seeds 42 and 113, 64 draws per variant per seed, independent seed 307 power reference with 32 walks (64 area for Vulkan). Identical pixels inside the tested focus mask at horizontal positions 0.3, 0.5, 0.7. A small boundary margin excludes squared radii from 0.08999 to 0.09. Peripheral errors increase, especially on DXR. Positions tested separately, not as a temporal jump. Experimental opt-in only. Compare within each backend. No full-frame quality parity claim.

Separate seed 151, 120 timed draws per variant, same-image gates independently for full and focus. In JSON, slots are full, focus, focus plus optimization, full plus optimization. Times are P50/P95/P99 in ms. DXR zero attenuation reduced full median 8.539 → 8.316 but lost on focus. Vulkan strip width 32 reduced focus 6.695 → 6.566 but missed the full-quality 1% gate. Output selected through the preview harness only. Measurements exclude compilation, tuning, saving and readback. Tail outliers remain. The benchmark writes display PNGs and selected focus PFM locally.

## #123/#122 CUDA grid traversal

CPU-built grid uploaded as flat node, cell and triangle-ID arrays. CUDA 13.2, sm_89, FP64, FMA contraction disabled. Same diagnostic rays as the CPU test. 3 warmups and 21 launches, CUDA event times. All 57,600 nearest depths exactly matched the CPU 128³ grid for each layout. No general precision guarantee.

|root / split threshold|index bytes|build + flatten ms|index allocation + upload ms|trace P50 / P95 ms|
|---|---:|---:|---:|---:|
|128³ / none|34,812,188|96.67|4.18|98.34 / 107.16|
|32³ / 128|8,515,404|110.83|1.22|132.56 / 138.30|
|32³ / 512|8,210,284|81.41|1.29|134.87 / 136.74|

Index excludes triangles, rays, outputs and allocator overhead. The CPU regression retest still favored two levels, 121.13 → 63.37 ms. On the GPU, the two-level index saved 75.5% at threshold 128 but median trace time increased 34.8%. No hardware AS replacement. The kernel is a software CUDA experiment, not DXR or Vulkan traversal. Divergence remains a hypothesis. No GPU grid construction or animated scene test.

## Reproduce

Use the existing resident builds, Python dependencies and assets from the previous report. Start CUDA compilation in an x64 VS 2022 developer shell. Run variance124.py first if its reference files are missing.

~~~powershell
$e='experiments/renderer-performance'
clang++ -O3 -std=c++20 "$e/paths121.cpp" -o out/paths121.exe
out/paths121.exe out/interiors/kitchen/kitchen.rt
nvcc -std=c++20 -arch=sm_89 --expt-relaxed-constexpr --fmad=false -O3 "$e/grid123.cu" -o out/gridgpu.exe
out/gridgpu.exe out/interiors/kitchen/kitchen.rt
python "$e/focus120.py" out/focus120
python "$e/kitchen_preview120.py" out/preview120 --focus 50
~~~
