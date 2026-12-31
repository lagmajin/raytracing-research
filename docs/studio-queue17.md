# Resident Wavefront dispatch costs with 17 WFL lights

Windows, RTX 4070 Ti, driver 621.47, MSVC Release, Junkshop normal.rt and
normal.wfl, 1920×1080, seed 42, adaptive 12 spp per update, depth 4. Both
logs report studio_sources=17, aperture 0.0624301 and focus 8.73. The
legacy direct_shadow lights count excludes Studio sources.

## Where the GPU time goes

[Raw timestamps by bounce](measurements/queue17-split.csv), ms for update
six, split diagnostic. Shading includes material, light selection, BSDF
and continuation. The last shadow interval includes retirement. Indirect
is the subtotal across all five columns for bounces 1–3, including their
shadows. It overlaps shading and queues.

|API|Intersection|Material queue|Shading|Shadow queue|Shadow|Total|Indirect subtotal|
|---|---:|---:|---:|---:|---:|---:|---:|
|DXR|37.34|5.20|32.94|4.80|25.21|105.49|74.50|
|Vulkan|33.74|4.78|43.17|4.75|26.20|112.64|82.22|

DXR spends the most in intersection and Vulkan in shading. The diagnostic
stages a per-lane record and dispatches two extra binning kernels per
bounce per sample with barriers. Its queue intervals include reading
those records. The original fused runs bracketing it took 91.89/91.46
and 101.43/99.28 ms respectively. Bypassing sorting took 104.51/107.05
ms (DXR/Vulkan). Losing coherence and leaving inactive lanes can cost
more than sorting saves. This test does not isolate warp stalls.

## Normal resident rendering

[Run log](measurements/queue17.csv). Batches f and h use one unsplit
reference per API followed by original / experiment / experiment / original
with identical hair layout within each pair. GPU timestamps exclude startup,
readback and file output. Median and nearest-rank P95 pool updates 2–20.
Peak MiB is sampled WDDM process dedicated usage including startup, so
transient allocations may be missed. No load-based exclusions. These
progressive sequences retain convergence state and have decreasing work.
They are not independent fresh renders or camera motion.

|API and hair layout|First ms|Median ms|P95 ms|Under 100 ms|Peak MiB|
|---|---|---:|---:|---:|---:|
|DXR single|337.27|158.97|199.63|0/19|1016.09|
|DXR guided 800|152.30 / 186.02|74.23|106.37|32/38|1033.70|
|DXR guided packed|111.36 / 191.67|74.30|107.40|33/38|1033.70|
|Vulkan single|242.10|168.06|229.92|0/19|1451.26|
|Vulkan oriented 832|113.76 / 114.03|75.30|110.65|30/38|1481.24|
|Vulkan oriented wrap-link|115.24 / 114.99|76.94|111.43|30/38|1481.24|

Final linear RGB PFM RMSE and max absolute difference against each API's
same-length single reference were zero. No claim about cross-API equality,
intermediate frames or error against ground truth. The last ten updates
in each original split run stayed below 76 ms. The initial updates miss
100 ms. The large gain over single comes from existing oriented hair BLAS,
not the new variants. Keep the existing selection policy. Neither packed
local offsets (same backing allocation) nor bounded bilinear wrapping plus
tree links earns a default. Alternative leaf sizes, unsorted shadows and
depth specialization also lack repeatable gains. External GPU contention
affected short runs, especially b, e and g. Batch d was incomplete before
enabling 128-thread Vulkan material variants and was repeated in g.

## Reproduction

Run experiments/renderer-performance/bench_wfl_stages.py with scene path,
fresh output directory, then the arguments below. Set BENCH_API to dxr
or vulkan, BENCH_LAYOUT_DXR=guided, BENCH_PLAN_DXR=4444434444443
(recorded pilot), BENCH_LAYOUT_VULKAN=oriented64. Use BENCH_FRAMES=20
for f/h. The stage diagnostic always uses six updates. The CSV gpu_ms
field holds per-frame times or, for a/e, four triples of stage times with
queue work assigned to its producer.

~~~
stages selected queue-base profile-queue packed-queue direct-queue shadow-queue queue-base
resident selected queue-base packed-queue packed-queue queue-base
resident selected queue-base wrap-link wrap-link queue-base
~~~

Ray Studio exposes Wavefront queue and Vulkan material controls. Use
--wave-queue packed/direct/shadow or --material-kernel wrap-link with
the original Vulkan queue. The split profiler is for diagnostics only.

Source review through sub1 87817b5e (323/324 Lightcuts cluster bounds)
suggests reducing the number of representative lights for larger trees.
This test preserves the original light distribution. No Lightcuts bound
or Julia speedup was transferred. Latest issue heads checked were #138
and sub1 #22. The unreviewed source cursor remains unchanged.
