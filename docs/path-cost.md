# Predicting expensive low-energy queries before traversal

[Efficiency-Aware Russian Roulette and Splitting](https://graphics.cg.uni-saarland.de/publications/rath-sig2022.html)
and the authors' [Mitsuba experiment](https://github.com/iRath96/ears/blob/4bf4049e00d512f7c92af7cd2ba0267db7b24440/mitsuba/src/integrators/path/recursive_path.cpp)
track both cost and a second moment. GPL-3.0 repository reviewed for
design only. No external code copied or run. Unlike the existing
Studio EARS pilot, this independent local Wavefront experiment has no
training phase, splitting, extra passes or history allocation. Unlike
the existing energy-only shadow roulette it prices each segment relative
to its incoming hit distance. Neither heuristic measures BVH node visits.

* segment selects plain diffuse shadow segments longer than half the
  incoming hit distance. Use unoccluded peak channel contribution per
  sample times 512, or 256 for segments longer than twice the incoming
  distance. Clamp to [0.25,1]. Reject before shadow queue insertion.
  The BSDF and light sample have already been evaluated.
* cost also tests diffuse continuations after the primary surface.
  Estimate work by remaining depth plus one for grazing directions
  (absolute cosine below 0.4). Use 32 times peak throughput divided by
  square root of work, clamped to [0.5,1]. Cancel before saving a new
  ray. Keep current direct lighting independent of this second decision.

Both use separate pixel/sample/depth salted draws and divide survivors by
their probability. For fixed X and independent Bernoulli(q) the expected
weighted contribution is X. This adds variance, makes no claim of exact
visibility, and gives no unbiasedness guarantee for the filtered adaptive
output. Long segments may be blocked immediately, grazing rays may miss,
and estimates ignore future bright emitters. Test against a reference.

## Reproduction

Windows Release, RTX 4070 Ti 621.47, DXC and glslang sidecars. Same
[fixtures and timing protocol](sparse-gi.md), 1920x1080, adaptive cap
4 spp, depth 4, seed 42 vs same-API 32 spp cap. References overlap
sample streams. Kitchen GPU workload timestamps exclude initialization.
normal = Junkshop, each launch reports median of seven resident trace
frames after two warmups. Order reversed on second launch. Query counts
come from separate counter builds. All 8,294,400 primary rays retained.
Additional diagnostic plane excluded from timings. No new beauty buffers.

~~~powershell
python tools/bench_path_study.py --build-only
python tools/bench_skip_gi.py --variant cost --ablate --out out/cost
python tools/bench_skip_gi.py --variant cost --out out/cost-more --apis dxr --scenes out/interiors/kitchen/kitchen.rt --rounds 4
~~~

Use tools/render.py --path-study segment or --path-study cost for offline
GPU beauty with the study settings. P99 and max below are per-pixel
maximum absolute channel changes in linear RGB vs the same 4 spp base.
RMSE uses the higher sample reference. A large change can restore a
highlight. At zero-based DXR Kitchen (1493,598), base red was 0.222,
segment 12.024 and reference 13.004. The nonlinear adaptive resolve
can switch filtering when the sample variance changes. Raw prefilter
images were not compared, so the exact cause is unresolved.

|Scene|Mode|A ms|B ms|Mean ms|Secondary|Shadow|RMSE|P99|Max|Pixels >1|
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|dxr-kitchen|base|61.894|63.036|62.465|23149787|14332807|0.30594448|0.00000|0.0000|0|
|dxr-kitchen|segment|67.196|56.161|61.679|23149787|9855740|0.30609209|0.02232|11.8048|76|
|dxr-kitchen|cost|54.478|55.472|54.975|22634126|9736456|0.30613996|0.02430|11.8048|85|
|dxr-normal|base|135.553|138.410|136.981|15013039|13561625|0.11180261|0.00000|0.0000|0|
|dxr-normal|segment|135.106|136.069|135.587|15013039|13288636|0.11180094|0.00076|1.8285|3|
|dxr-normal|cost|135.532|136.440|135.986|14753127|13187286|0.11183192|0.00190|5.1221|3|
|vulkan-kitchen|base|270.655|238.062|254.359|23149738|14334282|0.29980251|0.00000|0.0000|0|
|vulkan-kitchen|segment|256.554|241.454|249.004|23149738|9855746|0.29989428|0.02247|11.8090|69|
|vulkan-kitchen|cost|217.620|263.805|240.713|22633982|9736177|0.30007147|0.02450|11.9234|79|
|vulkan-normal|base|113.318|113.447|113.382|15013045|13561820|0.11179973|0.00000|0.0000|0|
|vulkan-normal|segment|116.895|116.094|116.495|15013045|13288930|0.11179816|0.00076|1.8319|3|
|vulkan-normal|cost|106.187|105.343|105.765|14753251|13187606|0.11182949|0.00190|5.1265|3|

Repeated same-mode images in the table matched exactly. Additional
alternating DXR Kitchen base / cost launches (ms) were 63.3221/58.6476,
68.6449/61.4205, 73.2416/60.8502 and 64.2488/60.8963. Six-pair medians
63.78545 to 59.7489 ms, 6/6 wins (-6.33%). Keep cost for throughput
experiments on DXR. Kitchen Vulkan reversed with order, so no reliable
win. Junkshop DXR segment won narrowly twice with slightly lower RMSE.
Junkshop Vulkan cost won twice but increased RMSE and peak deviation.
Retain explicit choices; no default changes given the local changes,
single seed and short runs. No claim of equal-quality speedup or
per-query RT core latency measurement. Project #97, sub1 #22 and sub1
654c8c0 unchanged during this test (latest Strassen study unrelated).
