# Diffuse continuation and constant material experiment

Windows, RTX 4070 Ti, driver 621.47, Release MSVC, Junkshop normal.rt
and normal.wfl, 17 Studio sources, 1920×1080, adaptive 12 spp, depth 4,
seed 42. Same hair layouts as [queue study](studio-queue17.md).
GPU timestamps include the first update here. Twenty progressive updates
share convergence state. Only the last image is read back. The peak is
sampled process dedicated WDDM memory including setup, in MiB.

|API / option|First ms (range)|Median ms|Nearest rank P95|Below 100 ms|Peak MiB|
|---|---:|---:|---:|---:|---:|
|DXR baseline|189.73–259.36|128.35|216.99|32/80|1033.70|
|DXR diffuse-rr|102.81–196.48|70.91|102.81|71/80|1033.70|
|Vulkan baseline|114.18–122.23|79.93|116.10|29/40|1481.24|
|Vulkan flat|117.11|78.96|112.47|15/20|1481.24|
|Vulkan diffuse-rr|110.76|74.34|107.21|16/20|1481.24|
|Vulkan flat-rr|113.28–116.87|76.78|111.91|31/40|1545.80|

[Raw GPU times and sampled load](measurements/gi17.csv). Batch b is
Vulkan, c and d are DXR. The single BLAS selected rows are image
controls only. Other GPU engines were substantially busier during DXR
baseline runs. The median gap cannot establish a causal speedup. Flat
avoids UV interpolation on untextured Vulkan materials and matched the
reference exactly. In six updates (a) it took 109.05 vs 108.17/108.02 ms
excluding the first, so the small gain in b was inconclusive.

The diffuse experiment keeps direct lighting and applies a separate
roulette draw before committing a non-specular diffuse continuation.
The probability is the maximum of five times peak throughput, 1.5 times
peak tint and a floor (0.75 on the first bounce, 0.5 later), capped at
one. Surviving throughput is divided by that probability. These are trial
settings. Conditional expectation is preserved for an independent draw
at fixed sample count, with increased variance. Adaptive stopping and
filtering do not inherit this guarantee.

First-update diagnostic counts use dedicated shaders. The counter plane
replaces the indirect postfilter history only in this separate pass.
Indirect counts include skin probes. DXR stable shadow traversal bypasses
the shadow counter. Primary counts also vary slightly with adaptive stopping.

|API|Camera before / after|Indirect before / after|
|---|---:|---:|
|DXR|22910376 / 22885661|41452788 / 37462466|
|Vulkan|22910442 / 22885943|41452918 / 37463778|

Against matched unthinned beauty, linear RGB RMSE was 0.007143 DXR
and 0.007147 Vulkan on update one, with maximum absolute deviations
9.264 and 9.273. Update 20 RMSE was 0.006175 and 0.006172. No independent
ground truth or equal-quality speedup established. Leave defaults intact.
The optional CLI switch is --diffuse-rr with --fiber-shadow auto.

Use bench_wfl_stages.py as in the queue study with BENCH_FRAMES=20,
resident selected queue-base diffuse-rr diffuse-rr queue-base for DXR,
resident selected queue-base flat-rr diffuse-rr flat flat-rr queue-base for
Vulkan. For separate first images and counts use bench_suffix_counts.py
with scene, output directory and API under the same layout environment.

Reviewed [scattering allocation](https://github.com/lagmajin/provable-skips/blob/b0ccfaec/experiments/tensor/scattering-order-ttd-boundary-optimization/note.md)
and the 06d556c8 follow-up summary. Only the hypothesis of reflectance
dependent allocation informed this independent experiment. The tensor
grid and thresholds are not surface path bounds. No third-party code
imported, no repository license reported. Latest issues #138 and sub1
#22 checked. Sub1 3979dd5c complex GEMM is unrelated. Unreviewed source
cursors unchanged.
