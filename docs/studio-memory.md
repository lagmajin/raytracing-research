# Ray Studio GPU memory and sampling experiments

Windows, RTX 4070 Ti 621.47, Release, Kitchen 1920x1080, seed 42,
4 spp depth 4. Standard global Wavefront. Two launches in opposite order.
GPU timestamps only. MSE and peak changes against the baseline in the
same run are regression checks, not comparisons to converged radiance.

## Control and local history

Run python tools/tune_studio.py out/interiors/kitchen/kitchen.rt --backend dxr
or use vulkan. The offline Balanced profile consults out/studio-history on
standard and .wfl scenes. Only layouts with exact output and over 2% savings in
every matched GPU pair qualify. This conservative rule is not a statistical
test. Each new round launches six processes for standard scenes or three for Studio. Calibration cost is additional.
Raw times and wall seconds are retained in the JSON. A changed driver,
API, seed, depth, sample count, binary or shader timestamp, scene contents
or tracked local OBJ/map metadata changes the key. Nested includes and
nonlocal paths are unsupported. Metadata cannot detect all dependency
changes (including MTL or edits preserving size and time). Clear stale
records when changing indirect dependencies. The existing Studio policy applies without a calibration record. Standard live view does not consume offline timings.

Custom packed uses the existing half throughput and octahedral direction
layout, seven instead of eight float4 planes (31.64 MiB less requested
storage, not measured VRAM). Sorted forces the material bins even when
the default would skip a homogeneous group. This is software reordering,
not hardware SER. Packed-sorted combines both.

## Independent shader experiment

python tools/bench_wave_memory.py out/interiors/kitchen/kitchen.rt --out out/new-wave-run

Only isolated sidecars use these macros. Early loads a float4 shadow
weight before traversal rather than only on visibility. The compiler
may sink it. Share tests wave-uniform light IDs. DXR broadcasts a light
index, Vulkan broadcasts triangle positions. No claim of a single 128-bit
machine load, cache hit increase or lower register pressure without ISA
and counter evidence. GPU ms in launch order by mode, all images identical.

|Backend|Base|Early|Share|Both|
|---|---|---|---|---|
|DXR|57.99 / 55.37|57.84 / 55.86|58.69 / 56.88|56.58 / 56.98|
|Vulkan|270.00 / 236.76|251.58 / 248.92|216.75 / 252.49|226.49 / 277.07|

Vulkan share averaged 234.62 vs 253.38 ms but reversed with order.
No default changes. See the follow-up below for material bins, geometry and CUDA. SASS remains unverified.

## Research queue

Reviewed new project issues 131 through 138 (no comments). Sub1 issue
22 unchanged. Read sub1 af717442 rendering/319 note only. It uses a
one-dimensional curvature bound and discontinuity guard, no real-time GPU
result. Do not transfer the bound to visibility or advance the entire
sub1 revision. Temporal GI under motion needs separate rejection tests.

* 138: independent C++ scalar mixture pilot below. No denoiser integration.
* 137: scalar higher-order pilot below. Full hair network untested.
* 136: clipped integral pilot below. No volume renderer integration.
* 135: sparse subpixel reconstruction needs fixed ray budgets.
* 134: photon merging and MIS require a separate transport path.
* 133: rare-event example overlaps, no learned variance correction tested.
* 132: conditional directional PDF and Jacobian tests outstanding.
* 131: temporal control variates and shifted visibility tests outstanding.

Previous CLAS/PTLAS, hardware SER and hybrid work remains isolated.
PTLAS uses a sphere-grid instance contract. Material SER requires compact
GI and split denoising. Attaching these flags to the standard global queue
would violate the current native interface. Pilot-pt reuses odd sample
suffixes within a draw, not temporal reprojection between moving frames.

## Issue 138

Read [MonteCarloGMM](https://github.com/treder/MonteCarloGMM/tree/571331411334c9fce7979b31630f048588f3fa04)
overview and MIT license. No external code or datasets used.
Build experiments/renderer-performance/gmm_pilot.cpp with clang++ -O2
-std=c++17. Core i7-13700KF, 1024 trials, eight EM iterations. The
scalar input is uniform [0.9,1.1] plus 32 with probability 1/128, mean
1.25. Raw doubles cost 8 bytes/sample, two moments 16 bytes, mixture
24 bytes/component excluding working storage. The batch fit still reads
raw samples. Max absolute first/second moment discrepancy below 1.01e-7
includes the component variance floor. Times are CPU fit only.

|spp|missed events (trials)|mean RMSE all K|tail probability MAE K=1 / 2|fit us K=1 / 2|bias clipping at 2|
|---|---|---|---|---|---|
|32|786|.496609|.007626 / .012268|3.73 / 6.57|-.242401|
|128|375|.246264|.007689 / .005615|9.53 / 25.27|-.242423|
|512|17|.128048|.007803 / .003109|50.72 / 109.54|-.242264|

K=3,4 gave no further tail MAE gain here. Preserving moments alone
cannot improve the sample mean. No RGB, temporal or equal-time claim.

## Calibration results

|API|base ms|packed ms|sorted ms|packed-sorted ms|packed RMSE / peak|
|---|---|---|---|---|---|
|DXR|59.24 / 60.45|56.27 / 56.57|60.36 / 56.77|56.54 / 57.26|0.04822 / 28.441|
|Vulkan|235.41 / 236.95|251.01 / 219.86|263.41 / 226.93|216.68 / 255.03|0.04039 / 28.438|

Sorting alone matched base, packing with or without sorting changed the
image. Both devices selected base. Verified lookup, seed invalidation and a
synthetic exact win. In Ray Studio, disable Keep GPU session and native
compute for offline calibration replay. The CLI uses --profile balanced.

Custom pilot-base, pilot-nrc and pilot-pt passed Junkshop 480x270 12 spp
finite output checks on both APIs. They deliberately omit RGB atlas
compression, normal/rough glass options, LUT and indirect filter and are
not Production comparisons. NRC is the existing per-pixel ReLU predictor.
These checks do not establish a speed win. Reproduce with
python apps/ray_studio/check_routes.py dxr out/interiors/studio/normal.rt --pilots
and repeat with vulkan.

## Material classification and geometry controls

Release RTX 4070 Ti, Full HD, 4 spp requested, depth 4, seed argument 42
(DXR), native Vulkan sampling sequence. Kitchen uses global Wavefront,
Junkshop normal.rt uses adaptive native hair, quality atlas and glass.
Use python tools/bench_bin_layout.py out/new-layout out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt.
Each pair is two independent launches with reversed order. GPU dispatch
timestamps exclude startup, BLAS construction and saving. Memory is maximum
reported local usage at the sampled stages (DXGI CurrentUsage or Vulkan
device-local heapUsage), not an allocation sum, peak or traffic counter.
All final RGB PFMs were finite and exactly matched the same backend's
first baseline (peak and RMSE zero). No cross-API or converged reference claim.

| scene/API | base ms | hot ms | vector ms | geometry control ms | base MiB | hot/vector delta |
|---|---|---|---|---|---|---|
| Kitchen DXR |55.92 / 61.73|56.13 / 56.84|62.86 / 59.32|62.67 / 57.96|980.88|0|
| Kitchen Vulkan |247.46 / 241.50|275.81 / 241.23|220.34 / 246.40|244.14 / 229.91|651.54|0|
| Junkshop DXR |273.10 / 233.80|135.63 / 284.36|280.61 / 131.84|85.51 / 195.17|1113.33|4 KiB|
| Junkshop Vulkan |111.99 / 107.82|106.73 / 104.30|see repeat|113.07 / 98.78|2819.17|64 KiB|
| Junkshop Vulkan repeat |109.32 / 112.95|101.66 / 106.70|111.30 / 105.19|omitted|2819.17|64 KiB|

Hot stores one class per material in a padded uint table for hit
classification. Shading retains all fields. DXR uses free t5, Vulkan uses
the end of the light SSBO. Vector fetches four classes and selects one.
DXIL rawBufferLoad mask 15 and SPIR-V OpLoad v4uint were checked.
Direct component indexing originally produced scalar SPIR-V (106.45 /
107.02 ms Junkshop). The repeat loads into a local vector first. No final
ISA width guarantee. Use offline Custom hot-bin or vector-bin. Vulkan
Junkshop hot won all four pairs, median 110.66 to 105.50 ms. An independent
Studio calibration (no timing instrumentation) then measured base
107.25 / 103.89, hot 149.66 / 104.44, vector 167.08 / 104.55 ms with
zero error. It selected base. The early win did not generalize. Standard
and Studio offline calibration can test these routes independently.

Kitchen DXR control enables vertex deduplication. Vulkan control adds
identity indices to normally unindexed triangles in both scenes. This
tests BLAS inputs, not shading fetches. Junkshop DXR control expands
indexed triangles with RT_NONINDEXED while retaining the triangle-only
memory policy. Applying memory policy to all BLAS instead gave RMSE
0.005455 and peak 9.1492, so that comparison was confounded. Additional
DXR paired base/expanded timings were 90.35/173.51, 91.49/118.85,
210.21/192.52, 91.37/84.38 ms. No consistent win. Geometry controls
did not change sampled local usage. Identity indices cost additional
host-visible storage. Retain current geometry defaults.

## CUDA Filmic

Set RT_CUDA_FILMIC_L2=1 for StudioPNG with CUDA Python bindings and an
existing sufficient persisting cache limit. The dedicated stream's access
policy covers the 431244-byte 33-cube within the existing 9 MiB allowance.
Restore the prior window on shutdown. No graphics API L2 control or new
VRAM reservation. Test filmic_l2.py with the Blender 5.0 Filmic directory
and four baseline PFMs. CUDA events, ABBA x6, 4 warmups then 40 kernels
per block, context cache policy reset between blocks, identical BGR bytes.
Median microseconds off/on: Kitchen DXR 47.576/47.821, Vulkan 52.070/52.044,
Junkshop DXR 43.110/43.085, Vulkan 43.122/43.136. Leave disabled. This
isolates conversion and excludes OIDN, transfer and file I/O.

## Issues 137 and 136

Independent CPU sanity tests in scatter_lod_pilot.cpp (clang++ -O2
-std=c++17), no external assets or model code. See sources.json.
For a geometric continuation probability q, expected events from order
three onward are q^3/(1-q). A ReLU spline fit to 65536 draws per knot
on [0,0.9] reduced RMS count error from 1.660 (truncation) to 0.0703.
Extending the test to 0.98 raised RMS to 3.265 and peak to 34.945.
This is a scalar proxy, not radiance or a validation of the hair network.

For a Gaussian-modulated cosine, skipping when exp(-omega^2/2) <= 0.001
removed 54/100 terms on a uniform longitudinal frequency grid. Peak
absolute skipped integral via midpoint quadrature rose from 0.00175
on [-8,8] to 0.2082 on [0,8]. Reject this full-line test on clipped rays.
No production volume or hair changes. Sub1 main and issue 22 unchanged.
