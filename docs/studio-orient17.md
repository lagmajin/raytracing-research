# Hair bundles in hardware instance space

Windows MSVC Release, RTX 4070 Ti 621.47, Junkshop normal.rt, WFL studio_sources=17, 51,328 strands, 1920x1080, adaptive 12 spp setting, depth 4, seed 42, no denoiser. Each process builds once then renders six resident frames. GPU times exclude setup, CPU grouping and output. Each launch reports the median of frames 2 through 6. Peak dedicated WDDM memory includes setup, sampled per process at roughly 10 ms, so short spikes can be missed.

The CPU subdivides each 4096-strand spatial batch by absolute tangent alignment (farthest seeds, four signed mean updates). Each nonempty group gets one rigid TLAS instance and local BLAS boxes. The world-space intersection shader, ordinal tie break and shading remain unchanged. Local endpoint bounds include radius and a floating-point guard. This is tested numerically, not proven conservative for arbitrary coordinate scales. Additional instances and overlapping boxes can hurt short, isotropic or sparse hair.

## Reproduction

Run after building both Release targets. The second command writes a local profile when the existing exact-image, load and repeatability gates pass.

~~~powershell
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/orient17a resident selected forest directions rotate oriented oriented2 oriented8 forest obb-count directions-count rotate-count oriented-count oriented2-count oriented8-count
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/orient17b resident selected leaf4096 oriented8 oriented8 leaf4096 selected --calibrate
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/orient17c resident selected calibrated
~~~

[Raw launch results](measurements/orient17.csv) and [shadow diagnostics](measurements/orient17-counts.csv). The separate count shader records procedural shadow candidates delivered before software rejection, not internal BVH node tests or all ray types. Early termination and enumeration order can change hit totals. These diagnostics are excluded from timings.

## Screening

Mean of the two bracket launches for forest, single launch for other layouts. All times in ms.

| Layout | BLAS | DXR | Vulkan | DXR candidates | Vulkan candidates |
|---|---:|---:|---:|---:|---:|
| Spatial |13|187.10|199.10|775138745|774196385|
| Four directions without rotation |52|196.82|211.65|810656625|809601588|
| Rotation alone |13|181.19|196.15|745511951|744760520|
| Two directions rotated |26|183.34|196.44|745479295|744438765|
| Four directions rotated |52|155.10|177.27|529899225|529101174|
| Eight directions rotated |104|132.29|155.75|353982310|353509234|

## Confirmation

Batch B, two launches each in reverse order, quiet class, means of per-launch medians and maximum peaks in MiB.

| API | Single ms / MiB | Spatial ms / MiB | Eight rotated ms / MiB | Time saved vs spatial |
|---|---:|---:|---:|---:|
| DXR |201.22 / 1014.09|185.51 / 1014.25|137.60 / 1016.05|25.8%|
| Vulkan |226.18 / 1418.70|209.91 / 1421.20|153.60 / 1425.35|26.8%|

All beauty outputs had zero final linear RGB RMSE and max absolute difference vs same-API single BLAS. Both calibrations selected oriented8. Fresh processes in C loaded 104 rotations and rendered in 128.09 and 143.97 ms respectively. Vulkan peak allocation varied across runs (spatial up to 1453.77 MiB in A). No claim of lower memory or performance under contention. Auto retains the previous fallback without locally measured wins. Use --fiber-blas oriented8 for explicit Production WFL runs. No global scene-specific default.

Source and issue check at both boundaries, latest issues #138 and sub1 #22. The current changes are independent of external implementations. Potential radiance interpolation and volume bounds require separate validation. No source cursor advanced for unreviewed changes.
