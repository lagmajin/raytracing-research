# Junkshop with Studio lighting and native strands

RTX 4070 Ti, driver 621.47, Windows Release MSVC. From the repository root with both GPU targets built and the matching normal.rt / normal.wfl and assets in place:

    python experiments/renderer-performance/bench_wfl.py out/interiors/studio/normal.rt out/wfl-bench

[GPU timestamps and process measurements](measurements/studio-wfl17.csv). Both loaders reported 17 sources (all have positive power in the sidecar), aperture 0.0624301, focus 8.73. Studio samples the tree. This does not mean 17 shadow rays per sample or equivalence to Cycles. Native strands, adaptive Studio path, quality atlas, indirect lighting, glass and normals retained. 1920 x 1080, 12 spp setting, depth 4, seed 42. No OIDN or presentation. Previous standard 2 spp depth 3 results without Studio sources cannot establish a scene speed ranking.

Each process renders six resident frames. Average of two within-process median GPU timestamp intervals (frames 2?6), forward and reverse order. Local MiB is process budget usage at completion, not peak allocation or a physical residency trace. Wall seconds cover launching through exit with final PFM. Auto is a separate single confirmation. Every final linear RGB frame compared to its own API's first original PFM had RMSE and max absolute difference 0. Intermediate frames, other seeds and cameras unverified. Clocks not locked. Small timing changes are indicative only.

|API / placement|GPU ms|Local MiB|Wall s|
|---|---:|---:|---:|
|DXR original|232.919|1114|4.930|
|pool|228.464|1115|4.636|
|pack|229.502|1009|4.719|
|release|362.380|1086|5.678|
|all|362.059|981|5.559|
|auto|228.325|1009|4.618|
|Vulkan original|258.297|2819|6.964|
|pool|254.058|2819|6.764|
|pack|254.769|2674|6.974|
|release|255.298|2756|6.916|
|all|257.533|2610|6.938|
|ray-hot|249.537|1269|6.495|
|virtual cold|622.041|1137|9.142|
|virtual warm|255.298|1230|6.766|
|auto|252.561|1269|6.172|

Offline Production GPU memory auto with WFL selects DXR pack and Vulkan ray-hot. No scene-name tests. DXR pool alone saved no memory. Both slow DXR configurations include stage release and scratch retirement, whose separate effects remain unresolved. Vulkan previously bypassed packing on the two-BLAS layout. Compact only the first triangle BLAS (220576640 to 67686400 bytes), retaining the strand instance address. Ray-hot adds full-ray packed vertices to pool, pack and release, avoiding full raster buffers. Virtual placement with the packed quality atlas found 95051 of 136193 pages. Cold host fallback was expensive and the warm saving over ray-hot was only 40 MiB, so virtual remains explicit. Other WFL scenes need replication. CLI original remains available.

Research checkpoint: project #138 and sub1 #22 unchanged, sub1 af717442. No external implementation imported.
