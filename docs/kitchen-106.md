# Kitchen · #106 conditional area sampling, #105–103 coordinate probes

## GPU experiment

[Per-seed measurements](kitchen-106.json) · [#109 baseline](kitchen-109.md) · [discrete #106 precursor](kitchen-109.md#108-to-106)

Windows Release RTX 4070 Ti 621.47, 1920×1080 Kitchen, depth four, triangle queries. Compare within backend against #109 balance MIS (DXR two walks, two primary light samples per walk, Vulkan four primary samples per lamp and two indirect walks). Each slot in a resident session gets five warmups, then eight alternating blocks of eight GPU timestamps. No image readback during timing. Median of seed P50/P95, mean linear RGB MSE against separate seed 307 #124 reference (32 walks, Vulkan 64 area samples). Initial seeds 42,113,151. JSON delta is against slot 1. Timings include guide construction and reverse lookup, exclude startup and file I/O.

The shader builds a bilinear density over each quad from inverse squared distances to the corners. Normalize corner mean to one and mix 20% uniform, giving a theoretical reciprocal bound of five. First invert the horizontal marginal, then the vertical conditional at the sampled horizontal coordinate. For endpoint values a,b, solve (b−a)x²+2ax=r(a+b) by rationalizing the positive root. No CDF table or learned visibility. Triangles retain their original distribution. This continuous specialization does not implement the deep TT model, HG slab or general path-space learning.

DXR multiplies emitter probability by UV density. Vulkan divides direct value by density and multiplies light PDF in MIS without changing the count used by shadow caches. Both recover UV on BSDF hits using the original quad basis. Vulkan searches light metadata by primitive ID. Only tested in the specified stochastic area path, not RIS, center sampling, temporal masks or linked lights. CPU FP32 replica on 131,072 positions using Kitchen lamp295 gives max CDF residual 2.99e−7, maximum forward/reverse density difference 1.20e−6 and constant integrals 0.999917–1.000262. This checks algebra and rounding separately from hardware ray hit errors.

| API / proposal, JSON order | P50 ms | P95 ms | MSE | Peak absolute error |
|---|---:|---:|---:|---:|
| DXR uniform |8.865|9.701|.341485|44.98|
| DXR horizontal only |9.759|10.399|.342266|44.51|
| DXR conditional |9.847|10.399|.339749|35.64|
| DXR conditional inverse fourth |9.788|10.365|.343968|34.20|
| Vulkan uniform |7.586|8.455|.286720|464.53|
| Vulkan horizontal only |7.759|8.638|.555450|1298.87|
| Vulkan conditional |7.760|8.703|.321899|693.82|
| Vulkan conditional inverse fourth |7.720|8.742|.364406|836.97|

DXR conditional improved MSE by 0.51% but cost 11.08% extra time. Reject as a speed optimization. Vulkan seed 113 dominates the conditional error. The distance proxy ignores shading, texture and occlusion. The earlier synthetic variance gain cannot be transferred to this scene.

## CPU feasibility in descending order

* #105. Full 256² grids, numerical TT unfolding ranks at relative tolerance 1e−4, estimated core entries in axis / interleaved / interleaved with reversible y XOR x order. Diagonal band 173224 / 332 / 260, sloped boundary 106070 / 926 / 926, one-cell diagonal slit 174760 / 64 / 32. XOR helps aligned features. No runtime or sampled QTCI claim.
* #104. Uniform midpoints through normal quantiles, orthogonal rotation and normal CDF. Check squared radius after inverse CDF. At 0°, 22.5°, 45° numerical matrix ranks at 1e−5 of peak singular value are 29/19/1 for an anisotropic normal, 37/30/65 for an occluded lobe. No universal angle.
* #103. Sixteen Bayesian quadrature points on 256 cells, maximizing posterior integral variance reduction per synthetic cost. Sweep 256 Gaussian centers. With .001 diagonal regularization broad RMSE .000124 vs uniform .001007, narrow .02247 vs .01850. Nominal 95% interval covers only 85.55% of narrow cases. With 1e−9 regularization narrow RMSE was 2.594. Treat confidence as heuristic. These are numerical probes, not GPU integrations.

## Reproduce

~~~powershell
$e='experiments/renderer-performance'
python "$e/variance124.py" out/variance124 # if missing
python "$e/screen114.py" out/rosen106 --rosen
python "$e/screen114.py" out/check106 --rosen-check --api vulkan
python "$e/check106.py"
python "$e/phase105.py" # NumPy and SciPy
~~~

Sub1 main 286f7942 unchanged in this batch. Outstanding changes relative to 89be7251 remain unreviewed. No marker advanced.

## Vulkan replication and decision

Additional seeds 233,349,457 reverse the ranking. Uniform P50 7.631 ms and MSE .433484 vs conditional 7.770 ms and .314896. Across all six seeds uniform → conditional median GPU time 7.606 → 7.761 ms and mean MSE .360102 → .318397, but median MSE .266142 → .280951. The large uniform peak at seed 233 affects the mean. Retain mode 2 as a Vulkan research option, with no default or equal-quality speed claim. Keep #109 for ordinary rendering on both backends.
