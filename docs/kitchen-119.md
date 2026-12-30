# Kitchen directional sampling and GPU cluster generation

[Per-run results](kitchen-119.json). Windows, RTX 4070 Ti 621.47, i7-13700KF, Release, 1920×1080. Sub1 unchanged at 286f7942. No upstream revision imported.

## #119 directional mixture

The earlier discrete lamp estimator did not sample continuous paths. This experiment folds a cosine proposal towards a pilot axis by rotating the unfavored tangent half through π around the shading normal with probability 0.25. This preserves solid angle and cosine. The mixture density is cosine/π multiplied by 1.25 or 0.75 on the two halves, with ordinary cosine for a near-zero projected axis. Use this density for throughput, competing direct light MIS and the previous PDF on light hits. Delta and visible-normal samples keep their proposals. This is a restricted directional mixture inspired by #119. It does not fit the full paper model or update lobes over time.

The global pilot compared baseline, −Z, +Y and +Z. Linear variance chose −Z on DXR but incorrectly preferred +Y on Vulkan. A bounded display proxy selected +Y on both and lost linear accuracy on DXR. The follow-up restricted the choice to baseline or −Z on each of 8×4 tiles. Pilot squared differences are capped at 64 only for training. Enable a tile for at least 2% estimated variance reduction. Both masks were all ones. The entire Kitchen profile therefore uses the cheaper fixed −Z variant. Only this static Kitchen view is qualified. Training and readback cost 11.2 s DXR and 16.8 s Vulkan through the tiled pilot including launch and compilation. The opt-in preview uses the frozen choice.

|API|proposal|linear MSE|mean GPU P50 ms|mean MSE × ms|
|---|---|---:|---:|---:|
|DXR|cosine|0.393324|8.829|3.473|
|DXR|−Z|0.347621|8.802|3.060|
|Vulkan|cosine|0.330662|7.455|2.472|
|Vulkan|−Z|0.249436|7.459|1.862|

Nine seed pairs pooled across three runs, including exploratory data. The fixed proposal won MSE on 9/9 per API. On the last three seeds alone MSE went from 0.39893 to 0.35175 DXR and 0.34879 to 0.26967 Vulkan. No stable same-spp speedup claimed. HDR outliers influence these means and reference noise remains. No matched-quality time or proof of absence of bias. Same API comparison only. Resident depth 4, DXR two walks, Vulkan four area and two indirect samples. GPU medians exclude startup and readback. Each seed has 80 timestamps per configuration. Reference uses seed 307 and 32 walks, 64 area on Vulkan. JSON rows give MSE, signed mean error, peak absolute error and GPU P50/P95/P99 in ms. Last experiment rows are baseline, fixed and tiled. In the guided preview both backends rejected their additional optimizations at seed 151. Focus reduces peripheral samples and remains optional.

## DXR preview

Agility 1.722.1-preview and DXC 1.10.2605.37-preview, experimental features enabled, standard tier query 1.2 and ClustersAndPTLASSupported true. [Microsoft DXR Part 2](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing2.html). Added albedo texture support for clustered shaders. Preview-only switches require compatible hardware. Both generate records in a compute dispatch before ExecuteIndirectRTASOperations. The CPU still supplies geometry, bounds on sizes, allocation and dispatch counts.

* --gpu-cluster-args uploads one 80-byte triangle record instead of 34,365 records (2,749,200 bytes). GPU patches IDs, counts and 64-bit addresses. The separate geometry-index array is still uploaded. Keep selectable for rebuild testing.
* --cluster-templates builds a template for 42 shapes and a second for the tail, then reads GPU addresses and emits 32-byte instantiation records. Template storage 4,096 bytes and reported scratch 264 bytes. Identical topology need not imply spatially similar vertices. Reusing the first shape group's hint positions across unrelated clusters may hurt traversal. This hypothesis has not been isolated. Do not select by default.

|mode|AS ms|dispatch ms|AS + dispatch ms|process s|
|---|---:|---:|---:|---:|
|classic|84.183|17.091|101.274|2.705|
|CLAS|20.302|19.627|40.281|2.614|
|GPU arguments|19.459|18.973|37.786|2.645|
|templates|14.149|164.951|179.059|2.727|

Six blocks reversing order, first discarded. Each column is a separate median over five fresh processes, 2 spp, seed 42, depth 4. This pipeline differs from the resident experiment. GPU arguments won 3/5 paired GPU totals and did not improve process time. Clustered final PFMs were byte-identical to each other. Compared with classic, 25 pixels changed, peak 9.54e-7. No global default change. Smoke-tested Cornell, including the single-template case.

## CPU limiting cases #117–115

Clang++ -O3, 500,000 draws each. Output columns are name, exact value, mean, variance, elapsed ms and variance × ms. A single timing run, not an engine speed measurement. All means within six estimated standard errors. These are partial probes, not ports of the complete papers.

* #117 two scalar layers, top reflection 0.04 or 0.8, base 0.9, transmission 0.97 each way. Sum escape contributions and roulette the remaining series. Variance × ms fell 0.378 → 0.00473 and 0.315 → 0.0188. Angular rough interfaces untested.
* #116 two HG angular events with g 0.5 or 0.9, endpoint cosine −0.8 or 0.8. Mixture samples either endpoint with equal probability and divides by the mixture PDF. Compare to the known HG convolution. Variance × ms improved in four cases. No spatial bridge, visibility or distance Jacobian.
* #115 extinction c + 0.8x on the unit segment. Competing constant free flight and residual delta tracking lost to ordinary delta tracking for c 0.1 and 3. No spectral coupling, negative weights or GPU volume integration.

## Reproduction

Use the Kitchen inputs and standard resident binaries from [earlier trials](kitchen-124.md). For the preview target set RT_AGILITY_SDK_DIR to the unpacked package and RT_DXC_PREVIEW_EXECUTABLE to its compatible preview compiler at CMake configuration. The interactive guided preview needs no pilot files. Use fresh output directories.

~~~powershell
$e='experiments/renderer-performance'
python "$e/guide119.py" out/guide119
python "$e/guide119.py" out/guide119b --robust
python "$e/tiles119.py" out/tiles119 --reference out/guide119
python "$e/kitchen_preview120.py" out/guidedpreview119 --guided
cmake --build out/build722 --config Release --target rt_dxr_agility
python "$e/templates119.py" out/build722/Release/rt_dxr_agility.exe out/gpu119
clang++ -std=c++20 -O3 "$e/transport117.cpp" -o out/transport117.exe
out/transport117.exe
~~~
The tiled run used the previously generated out/variance124 reference with the same settings. #114 and earlier are outside this batch.
