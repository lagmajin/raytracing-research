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

## Cold offline DXR clock variation

RTX 4070 Ti, Windows Release, native PFM, same inputs as above. Run
python tools/bench_studio_clocks.py out/interiors/studio/normal.rt dxr out/clock-test 12 --abba --tail
in a new directory. Omit --tail for the after-load comparison. Omit both
flags for the original route. For the separate AS control use --contiguous.
The benchmark is for one NVIDIA adapter. It samples NVML graphics clocks
at roughly 5 ms intervals. The device updates its reported value more
slowly. The displayed interval is estimated backwards from the CPU fence
message by the dispatch duration. These are coarse observations, not
per-warp counters. Wall time includes process startup and native PFM
writing, excluding Python postprocessing and image comparisons.

The first six early launches measured 219.0, 199.9, 113.4, 283.5,
187.5 and 118.1 ms. The three slowest showed 690-840 MHz, the two
fastest 2235-2610 MHz. Reported local usage stayed at 1167413248 bytes.
In the 283.5 ms run individual samples took 74.9, 83.7, 78.0 and 44.1 ms.
This is consistent with clock ramp during dispatch. It does not rule out
preemption or prove absence of residency events. NVML showed a high
clock during CPU preparation followed by a drop before tracing.

Keeping AS commands together with tracing alone gave 167.23 ms median
(123.58-223.45 ms) across six runs. Keep it opt-in. Deferring device
creation until after scene loading gave 90.60 ms median (88.26-91.68 ms),
all at reported 2610 MHz. The original and deferred wall medians were
3.605 and 3.557 seconds. In a subsequent ABBA x2 comparison early/late
GPU medians were 162.15/92.88 ms but wall medians were 3.104/3.223 s.
Changing initialization can lose CPU overlap even with better GPU times.

The tail variant starts the device at load completion or 1.5 seconds
into loading, whichever comes first. This is an empirical scheduling
heuristic, not a driver timeout. ABBA x3 raw early/tail dispatch times
in ms were [90.33,91.93,90.70,160.32,95.76,100.03] and
[88.97,92.05,90.60,95.75,93.85,93.12]. Median 93.84 to 92.59,
population SD 25.04 to 2.20, native process median 3.189 to 3.038 s.
One early outlier dominates the spread. No hard latency guarantee.
Enable tail for Balanced offline native DXR on this adapter/driver at
4 spp depth 4. Other profiles can use --device-start tail. No changes
to live sessions, standard Kitchen or Vulkan. Timings above compare
the same Production shading route, not Balanced's separate shadow policy.

Controls (three launches, GPU median, native process median, sampled local MiB)
were Kitchen DXR 56.98 ms / 2.267 s / 980.88, Kitchen Vulkan 218.29 ms /
8.375 s / 651.54, Junkshop Vulkan 105.76 ms / 7.423 s / 2819.17.
Junkshop DXR used 1113.33 MiB. All comparisons to the previous same-API
4 spp PFM had peak absolute error zero. No driver settings, extra samples
or dummy workloads were used.

## Issues 135 and 134

Newer issues 138-136 already have pilots above. Sub1 main af717442 and
issue 22 were unchanged. Independent CPU controls in sparse_merge_pilot.cpp
(clang++ -O2 -std=c++17), 256 trials on a synthetic 1024-element line.
With 512 observations and neighbor reconstruction, MSE was 0.00012309
for uniform systematic sampling and 0.00002194 using a perfectly aligned
prior edge estimate. Shifting that prior by 16 worsened it to 0.00015893.
This tests the density allocation premise only, without a trained network.
At 16384 photons per trial the periodic box merge reduced MSE from
0.01566 to 0.00370 at radius two but the narrow peak mean fell from
2.582 to 2.255 (target 2.6). Radius 32 gave MSE 0.01580 and peak 0.766.
No VCM MIS or production integration. Both cases need separate local
quality guards before deployment.

## Offline scene placement

RTX 4070 Ti driver 621.47, Release. Both APIs 1920x1080 requested 4 spp,
depth 4, seed 42 on DXR and the native Vulkan sequence. Kitchen global
Wavefront and Junkshop normal.rt adaptive native hair, original materials.
Reproduce with python tools/bench_scene_memory.py out/new-placement out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt.
ABBA launches, GPU workload timestamps and native process wall seconds
including PFM export. Reported usage is sampled device-local memory
(DXGI CurrentUsage or Vulkan heapUsage), excluding host staging.
Compare raw floats within each API. Production shading, explicitly
selected placement. Balanced selects the retained placement per backend
and scene representation independently of its other shading options.

### Why Kitchen was slow

The previous Vulkan standard path used host-visible scene buffers
and ran a full raster pass before a Wavefront kernel that generates
its own camera rays. DXR had no raster cost. In an instrumented run
(RT_STUDIO_STAGES, RT_GRID_WAVE pointing at the same standard SPIR-V
prefix to enable global timestamps), total Vulkan workload was 236.22 ms.
Three wave stages summed to 13.65 + 105.34 + 5.48 ms. About 112 ms
was outside those stages, including raster and synchronization. With
--local-scene alone this fell to 33.63 ms total and 8.41 + 17.04 + 5.97
ms for those stages. This isolates placement, without claiming a PCIe
counter measurement. Additional local runs ranged from 34 to 105 ms.
DXR phase zero fell from 36.36 to 10.47 ms in the same placement test.

The new ray-only Wavefront path omits the raster draw and shrinks unused
attachments from 176947200 bytes to 1024 bytes. Camera and queue dimensions
now come from outputImage. The first prototype read the 1x1 dummy image,
yielding 0.48 ms and peak error 969.37. Rejected and repeated both arms
after fixing dimensions. Compact preserves FP32 position, shading normal
and UV at 32 instead of 160 bytes per vertex. In Kitchen compact lowered
usage to 847.29 MiB but took 161.96 / 94.79 ms, versus wide 31.97 / 31.17
in a second test. No claim that compression alone caused this gap.
Using compact with pipeline setup took 143.76 / 77.98 ms. Both were
slower than wide. Studio already promotes buffers on both APIs.

### Final ABBA results

| Scene/API | Original GPU ms | Candidate GPU ms | Mean wall s, original to candidate | Sampled MiB | Decision |
|---|---|---|---|---|---|
| Kitchen DXR |64.08 / 60.86|30.92 / 31.66|2.659 to 2.731|980.88 to 1129.59|local for Balanced |
| Kitchen Vulkan |236.15 / 233.80|32.90 / 32.27|9.157 to 8.998|651.54 to 1375.86|wide for Balanced |
| Junkshop DXR |200.02 / 158.21|315.89 / 300.73|3.634 to 3.740|1113.33 to 783.69|reject host buffers |
| Junkshop Vulkan |111.37 / 108.33|93.16 / 243.99|7.238 to 6.839|2819.17 to 1476.67|compact opt-in only |

All candidate and baseline repeats had zero peak difference and zero
RMSE against the first same-backend frame. The DXR Studio control removed
--local-scene. The prior late device scheduling policy remains separate.
An earlier Junkshop Vulkan pair gave 108.08 / 112.00 vs 102.84 / 105.01
but the final candidate spike prevents automatic adoption. Two launches
are insufficient for tail statistics. Kitchen GPU speedups of 2.00x and
7.21x trade device memory for dispatch time. No general wall-time win.
Automatic placement only applies to offline standard scenes on the tested
adapter and driver at the measured sample count and depth. For limited
VRAM select --scene-memory original. No memory-pressure fallback tested.

### Research queue, issues 133 to 131

Sub1 af717442 and #22 unchanged. Independent synthetic CPU checks,
clang++ -O2 -std=c++17 experiments/renderer-performance/distribution_pilot.cpp.
No external implementation, network weights or renderer adoption.

* #133: 4096 trials of 256 lognormal samples. Correcting the inverse log
  mean with half the log variance reduced MSE from 0.00654 (ordinary
  mean) to 0.00582. Adding +100 with probability 0.001 reduced the
  corrected estimate's mean by 0.0766 relative to target 1.1. Lower
  MSE alone hides bias. No complete StatER denoiser.
* #132: 512 squared midpoint quadrature on uniform azimuth and z,
  correlated target with uniform marginals. Independent proposal variance
  0.15042, interpolating conditional slopes at 4 and 16 intervals gave
  0.00864 and 0.0000592. Mass one numerically. No neural training.
* #131: binary temporal control, known prior mean 0.5, 4096 independent
  calibration pairs then 65536 tests. At 50% flips a unit coefficient
  raised MSE from 0.25 to 0.499. Fitting reverted to 0.25. No reservoir
  shifting or visibility guarantees inferred from this control.

## AS scratch lifetime and offline preparation

RTX 4070 Ti, driver 621.47, Windows Release. Kitchen and Junkshop
normal.rt at 1920x1080, 4 requested spp, depth 4, native PFM. Production
shading for both arms. Use python tools/bench_scene_memory.py out/new-run lean out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt.
Previous placement is held fixed: DXR local with tail device start on
Studio, Vulkan wide for Kitchen and compact for Junkshop. ABBA for DXR,
ABBA BA for Vulkan. The stream argument instead of lean tests early
vertex transfer on Vulkan. Wall time covers the native process including
PFM writing. Memory is sampled device-local usage at renderer markers.
This does not measure the peak during construction or host staging.

DXR drops the temporary acceleration structure UAV references after
the build fence completes and before allocating the path queues.
Vulkan uses the beginning of the Wavefront buffer as build scratch
only if large enough, with an AS-to-transfer/indirect/compute barrier
before initialization. Live sessions and grid studies are excluded.
The lean path combines this with fast OBJ load and pipeline setup.
Vulkan moves vertex preparation ahead of device creation. Stream instead
submits the vertex transfer during pipeline preparation on the same queue.
Original and candidates retain the same precision and sample sequence.

DXR results (two launches per arm, original then lean):
* Kitchen 31.33/31.64 to 31.11/31.61 ms, 2.268 to 1.556 s mean wall.
* Junkshop 95.91/95.97 to 96.85/95.35 ms, 3.365 to 3.188 s mean wall.
* No meaningful dispatch win. Retain lean for preparation time and
  lower local usage. Compact mesh gave Kitchen peak error 1.67e-5,
  compact faces and trace mesh 0.03969. Reject all three for exact parity.

Vulkan negative controls: early vertex transfer gave Kitchen 208.77,
65.43 and 69.75 ms vs 33.25, 136.36 and 47.12 ms. Junkshop 226.91,
100.00 and 190.16 vs 106.23, 103.78 and 129.31. No automatic adoption.
Packing Kitchen vertices with early transfer reached 818.17 MiB but
72.94 and 72.84 ms, versus wide 32.39 and 68.40. Keep wide for Kitchen.

Issues unchanged through #138, sub1 af717442 and #22 unchanged.
Rechecked #130 and #129 against kitchen-retry130.md and cpu-eager-shadows.md.
Existing material-aware CPU UV deferral and prior short-interval failures
remain as recorded. For Vulkan quad expansion, reuse the two shared
corners' computed UVs and shading normals while keeping triangle-local
barycentrics. Six evaluations become four per quad, no savings for triangle
meshes. Both final Vulkan arms include this change. No isolated timing claim.
#128 multi-hit remains diagnostic per issue-128-multi-hit.md.

Pooled two alternating runs per API, four launches per arm on DXR and
six on Vulkan. Original to lean, medians except for worst GPU time.

|Scene/API|GPU ms|Worst ms|Wall seconds|Sampled local MiB|
|---|---:|---:|---:|---:|
|Kitchen DXR|31.39 to 30.87|31.64 to 31.61|2.216 to 1.541|1129.59 to 1071.34|
|Junkshop DXR|93.45 to 93.88|95.97 to 96.85|3.364 to 3.169|1113.33 to 1085.14|
|Kitchen Vulkan wide|69.56 to 31.85|87.76 to 66.12|7.340 to 4.018|1375.86 to 1346.73|
|Junkshop Vulkan compact|105.73 to 100.25|111.27 to 201.15|6.570 to 5.284|1476.67 to 1413.11|

All finite linear RGB films had zero maximum absolute difference and
zero RMSE against their same-run, same-API reference. Saved Vulkan
baseline films before and after quad reuse also matched exactly.
This does not compare different APIs or compact against wide.
Local usage samples can miss allocation peaks. GPU variability, including
the 201 ms outlier and prior Kitchen runs near 32 ms, precludes a stable
kernel speedup claim. The bundle primarily saves preparation and memory.

Balanced uses lean on the measured adapter/driver at 4 spp and depth 4
for offline local DXR and wide or explicitly packed Vulkan beauty.
Studio Vulkan keeps its existing default layout. Production stays opt-in.

## Measured offline selection

Supersedes the fixed Balanced rules above. No filename, resolution, device
name or vendor threshold selects a route. Run tools/tune_preparation.py
with the scene and --backend dxr or vulkan. The existing scene/adapter
fingerprint is shared once per command. Adapter detection uses nvidia-smi
or a single Windows video controller. Hybrid device identity remains
ambiguous. Only the RTX 4070 Ti has been measured. History limitations
listed above still apply. No automatic startup calibration or live tuning.

The standard reference is Production with original placement. DXR tests
local lean (tail device start for Studio), Vulkan wide and compact lean.
Require exact finite RGB in each round, GPU time no more than 102% of
the paired baseline and sampled local bytes no more than 130% by default.
Minimize worst paired wall ratio multiplied by max(1, local byte ratio),
requiring <0.98 in every pair. These are engineering thresholds chosen
during exploration, not statistical significance or a physical VRAM cap.
Explicit options, guides, studies and live views bypass preparation tuning.

Windows Release 621.47, 1920x1080, 4 requested spp, depth 4, DXR seed 42,
native Vulkan sequence. Two rounds in reverse order, medians per mode.
[Raw calibration](measurements/offline-preparation.json) uses kitchen.rt,
room.rt and normal.rt. Classroom fixture.rt was rejected by both Wavefront
paths. No changes were made to its materials or camera to force eligibility.
Native wall includes PFM writing. GPU is workload/dispatch, local MiB the
largest marker sample per launch, not peak or host memory. An incomplete
Vulkan launch with missing timing was discarded and the full block rerun
with separate stdout and stderr. No sample or shader settings changed.

|Scene/API|Modes in order|GPU ms|Wall s|Local MiB|Selected|
|---|---|---|---|---|---|
|Kitchen DXR|original/local|59.25/30.94|2.24/1.52|981/1071|local|
|Kitchen Vulkan|original/wide/compact|238.29/65.63/68.86|7.65/4.21/4.13|652/1347/818|compact|
|Classroom DXR|original/local|64.58/34.66|3.16/1.37|429/467|local|
|Classroom Vulkan|original/wide/compact|125.14/60.13/36.25|6.64/3.60/3.47|579/729/507|compact|
|Junkshop DXR|original/local|133.61/94.55|3.44/3.37|1113/1085|original|
|Junkshop Vulkan|original/wide/compact|104.57/144.82/145.87|6.93/5.77/5.47|2819/2585/1413|original|

Independent single Production then Balanced confirmation including command
construction in wall time. Same API linear PFM peak difference and RMSE
zero throughout calibration and confirmation. No cross-API parity claim.

|Scene/API|GPU ms|Wall s|
|---|---|---|
|Kitchen DXR|58.34 / 30.68|2.24 / 1.57|
|Kitchen Vulkan|222.61 / 208.91|7.43 / 4.29|
|Classroom DXR|66.74 / 33.10|3.28 / 1.68|
|Classroom Vulkan|110.79 / 35.23|6.54 / 3.59|
|Junkshop DXR|95.47 / 114.12|3.07 / 3.03|
|Junkshop Vulkan|112.82 / 108.89|6.47 / 6.36|

Junkshop ran identical routes twice, illustrating timing noise. Kitchen
Vulkan did not repeat the large dispatch win. Classroom lookup alone took
0.32-0.35 s. Calibration is additional and may not amortize for single use.

### Issue 135 follow-up

Latest project #138 and sub1 af717442 / #22 unchanged. Reviewed #127
Dwivedi, #126 light tree and #125 regularisation against previous work.
None is an exact placement change. Do not silently combine them.
For the earlier #135 pilot (balintio/fssa revision in sources.json,
Apache-2.0, independent CPU implementation), extend the edge mask by 16
cells each way before systematic allocation. Build sparse_merge_pilot.cpp
as above. All 128/256/512/1024 budgets matched in 256 trials per case.
At 512 observations and 16-cell history shift the original adaptive MSE
0.000158927 fell to 2.43e-10. At shift 32 it rose from 0.000158933 to
0.000275408, worse than uniform 0.000123087. Narrow synthetic features
and constant background favor this mask. No learned inference, scene
speedup or GPU reconstruction claim. Keep experimental.

## Offline timing feedback

Use tools/tune_preparation.py with --rounds 3 --backend dxr or vulkan,
then tools/render.py with --profile balanced --spp 4. Production remains
the control. Same platform and inputs as measured offline selection.
[Three paired rounds](measurements/feedback-preparation.json), alternating
order, local usage at markers only. All PFM peak and RMSE differences
against the first same-block original were zero. Times include outliers.

|Input|GPU median ms (range), original to selected|Native wall s|Local MiB|
|---|---|---|---|
|Kitchen DXR local|57.05 (55.98-58.50) to 30.63 (29.67-30.82)|2.18 to 1.54|981 to 1071|
|Kitchen Vulkan host-packed|256.76 (227.28-260.64) to 122.82 (119.22-171.53)|7.64 to 4.40|652 to 452|
|Classroom DXR local|65.30 (64.53-65.42) to 33.08 (33.06-33.84)|3.05 to 1.31|429 to 467|
|Classroom Vulkan compact|145.45 (115.16-159.33) to 35.73 (35.58-36.28)|6.49 to 3.46|579 to 507|
|Junkshop DXR local|211.53 (100.85-260.71) to 95.48 (89.74-97.54)|3.44 to 3.14|1113 to 1085|
|Junkshop Vulkan compact|109.36 (108.58-113.85) to 104.26 (101.37-107.37)|6.91 to 5.17|2819 to 1413|

Kitchen Vulkan first control 221.32 ms. Wide exceeded the memory limit
(1347 MiB). Compact ranged from 31.35 to 226.19 ms, failing the 2% paired
GPU guard against 221.32. The second block keeps the 32-byte ray-only
format but omits explicit local staging. Its spread was lower than local
compact, higher than its own control. Host-visible memory can still reside
on device. Host RAM and bus traffic were not measured. Classroom also
qualified for host-packed (116.75 to 63.41 ms, 579 to 396 MiB), but the
first local choice already passed. Studio lights require local buffers.

The feedback signal is GPU elapsed time, not attribution to other processes.
Two successive jobs above both 130% of the selected calibration median
and the original median trigger an original pair. Retain original for four
more jobs only if the pair saves over 10% GPU and 3% native wall against
the slow pair. Otherwise hold preferred for four. No cancelled or failed
job is required to update history. State expires after five minutes or
recalibration. Concurrent writers may lose updates. The control can use
more memory than the chosen layout. No in-flight command cancellation,
resident viewport retuning or guaranteed reduction in variance. Unit
tests replay isolated spikes, persistent load, wall regression and cooldown.

Independent CLI confirmation, one Production then Balanced launch each.
Wall includes Python startup and history lookup. No outside load was
forced. This confirms real routing and zero pixel differences, not
sustained switching under contention. Trial runner called measure and
save separately. Automatic retry orchestration was assembled afterward.

|Scene/API|GPU ms|CLI wall seconds|
|---|---|---|
|Kitchen DXR|56.42 to 31.12|2.36 to 1.85|
|Kitchen Vulkan|254.01 to 112.75|7.82 to 4.37|
|Classroom DXR|63.54 to 34.18|3.31 to 1.90|
|Classroom Vulkan|147.65 to 37.32|7.16 to 4.13|
|Junkshop DXR|125.46 to 95.18|3.60 to 3.44|
|Junkshop Vulkan|108.29 to 116.73|7.26 to 5.75|

The Vulkan Junkshop GPU win did not repeat. Keep the route under measured
Balanced only for memory and wall savings. Neither the outlier-heavy
DXR baseline nor the small sample ranges establish a general speed ratio.

Latest issues unchanged through #138. Sub1 af717442 and #22 unchanged.
Issue #135 CPU control extended with sentinel observations immediately
outside the expanded history mask. Reuse all four samples in the budget.
At shift 32 and 512 samples MSE fell from 0.000275408 to 0.000128503,
still above uniform 0.000123087. A feature moving between probes can
escape detection. Exact budget checks passed at all four densities.
The synthetic positive field uses zero for missing samples. This is not
a production HDR reconstruction filter.
