# Kitchen resident trials for issues 125, 129 and 130

RTX 4070 Ti, 621.47, 1920×1080, triangle queries, depth 4, DXR motion single 2 samples, Vulkan 4 area and 2 indirect samples. Compare within each backend. GPU times exclude loading, output and host IPC. [Block data and roughness tests](kitchen-retry130.json).

Run from the root with built resident executables, Kitchen under out/interiors/kitchen, dxc, glslangValidator, NumPy and psutil. Use fresh output directories.

```
python experiments/renderer-performance/resident_retry130.py out/retry-130
python experiments/renderer-performance/host130.py out/retry-130
python experiments/renderer-performance/opsr125.py out/opsr125b
```

## Moving views

GPU median / P95 in ms over eight rotating blocks of 32 poses with three warmups per variant per block.

| API | baseline | #130 wide | #130 steep downward only | #129 UV skip |
|---|---|---|---|---|
| DXR |6.368 / 7.256|6.489 / 6.992|6.427 / 7.042|6.476 / 7.103|
| Vulkan |7.287 / 7.928|7.329 / 7.975|7.321 / 7.992|7.281 / 7.931|

All four saved views matched baseline linear RGB exactly. The short interval retries full range on miss. Restricting depth-two queries to y < −0.8 reduced the median penalty but did not recover baseline. UV omission depends on Kitchen material usage. No default change or general equivalence claim.

## Host

Ten alternating pairs of 64 commands each, medians of per-block averages in ms/frame. Grouping 16 known poses in one pipe write keeps the GPU submissions separate.

| API | commands/write | elapsed | GPU | elapsed minus GPU | process CPU |
|---|---:|---:|---:|---:|---:|
| DXR |1|6.683|6.401|0.281|0.244|
| DXR |16|6.632|6.418|0.219|0.244|
| Vulkan |1|7.528|7.235|0.286|7.568|
| Vulkan |16|7.463|7.216|0.220|7.568|

Process CPU sums user and kernel time across renderer threads at coarse resolution. It can overlap GPU work. Vulkan consumes about one core. The fence wait is a profiling candidate, but these measurements cannot attribute CPU cycles to a driver or establish GPU starvation. Keep batching for offline tests only.

## Fixed path roughness attenuation

[Weier et al., equation 11](https://jo.dreggn.org/home/2021_opsr.pdf) with fixed gamma (JSON numerator divided by 256), no trained table. Zero attenuation matched baseline. Static view, mean linear RGB MSE over seeds 42 and 113 against separate baseline seed 307 with 32 walks (64 area samples on Vulkan). Two timing runs with 48 measurements per low-sample configuration each. Edge ratio measures RMS spatial differences of clipped RGB channel mean relative to the same-seed baseline, second run only.

| API | gamma | MSE | GPU ms run 1 / 2 averaged over seed medians | 32-walk edge ratio |
|---|---:|---:|---:|---:|
| DXR |0|0.389758|8.432 / 8.583|1|
| DXR |0.125|0.388852|8.046 / 8.359|0.99765|
| DXR |0.5|0.390185|8.091 / 8.196|0.99535|
| Vulkan |0|0.265066|7.155 / 7.205|1|
| Vulkan |0.125|0.263570|7.189 / 7.219|0.99518|
| Vulkan |0.5|0.262571|7.142 / 7.046|0.99246|

Keep DXR 0.125 experimental. Vulkan 0.5 trades contrast for lower MSE and inconsistent timing. The reference is noisy, especially Vulkan (peak paired 32-walk RGB difference about 228). Global edges include noise and cannot establish local reflection fidelity. More seeds and isolated glossy regions are needed before adoption. No trained OPSR or other scenes tested. Sub1 head 286f7942 concerns quadrature and was not ported.

## Backend-specific follow-up

Run the scripts in experiments/renderer-performance from the repository root.
[Extended results](kitchen-backend125.json) include both accepted and rejected selections.

* opsr125.py out/opsr125c --extended-dxr uses a 64-walk reference and eight fresh seeds. Mean seed medians in milliseconds were 8.430 baseline, 8.096 gamma 0.125 and 8.105 gamma 0.0625. MSE was 0.381716, 0.381030 and 0.382730 respectively. The stronger filter improved MSE on seven seeds but changed edges. Retain as approximation only.
* slots125.py out/opsr125c rotates all four slots at seed 151. Mean GPU medians were 8.310 baseline, 8.110 zero, 8.032 gamma 0.125, 8.051 gamma 0.0625. The zero control matched all nine extended images. The observed speedup cannot all be attributed to changing the light paths. Different DXIL does not establish the hardware cause.
* dxr_exact125.py out/exact125 [--seed 151] builds both binaries, checks the actual frame, then applies the existing paired speed and tail gates twice. Seed 42 retained baseline (8.330 vs 8.228 ms). Seed 151 selected zero (8.237 vs 8.063 ms, P95 8.959 vs 8.803 ms). Only use for offline selection. The full harness took 10.9-11.3 seconds including compile and validation. The selected binary and PFM are in the output folder. Revalidate for each input and device.
* nap130.py out/retry-130 after rebuilding rt_nri_vk_gbuffer_probe tests RT_VK_RESIDENT_NAP in ABBA order. Each run measures 256 poses and checks one saved frame. Mean elapsed per frame averaged 7.459 ms off vs 7.574 on. Renderer CPU time was 0-0.122 ms/frame even off. Earlier high CPU use did not reproduce. Different builds and load prevent causal attribution. Keep off.
