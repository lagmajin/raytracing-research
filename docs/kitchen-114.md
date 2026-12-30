# Kitchen · image-space termination, variance filtering and #114–112

RTX 4070 Ti 621.47, Windows Release, 1920×1080, depth 4. [Raw results](kitchen-114.json).
The first two sweeps use resident GPU draw times (no startup or image transfer), five warmups then eight alternating blocks of eight per variant. Table reports median of three seed medians in ms and mean linear RGB MSE against the [#124](kitchen-124.md) independent seed 307 reference (32 walks, Vulkan 64 area samples). Seeds 42, 113, 151. DXR two walks, Vulkan four area samples and two indirect samples. Compare within API and sweep only. JSON rows follow each table in order, gpu_ms is P50/95/99, delta is max absolute difference from row index 1. Timings include the entire shader. No isolated bandwidth, occupancy or kernel speedup inferred.

| Camera estimator | DXR ms | MSE | Vulkan ms | MSE |
|---|---:|---:|---:|---:|
| Full |8.8197|.389683|7.6013|.291265|
| Half survival |7.9903|.909966|7.0736|.727075|
| Half, paired seeds |7.7394|.631945|6.8390|.875405|
| Three quarters, paired |7.7691|.469610|7.1560|.565462|

[Image-Space Russian Roulette](https://cglab.gist.ac.kr/siga26isrr/) motivated this restricted pre-camera residual test. Each 8×8 group randomly chooses one side A per horizontal pair and uses a common tile ticket I for the opposite side. A + I(B−A)/p preserves B in expectation given independent Bernoulli survival. Expected savings (1−p)/2. No proof of hash independence, visibility-aware shifts or full paper reproduction. Existing paired_rr concerns bounce survival. Signed HDR must survive until evaluation. At p=.75 up to 25,099 DXR and 56,656 Vulkan pixels have negative channels. Even this setting loses on MSE × time on both APIs. Reject for defaults. Full-frame single draws only, no accumulation or diagnostic outputs.

| Spatial pass | DXR ms | MSE | Vulkan ms | MSE |
|---|---:|---:|---:|---:|
| Off |8.9641|.389683|7.7129|.291265|
| Global intermediate |8.7680|.194465|7.5723|.128736|
| Shared FP32 |8.9984|.194465|7.5968|.128736|
| Shared half guide |8.9216|.194612|7.5852|.128748|

[SVGF memory study](https://jcgt.org/published/0015/01/02/paper.pdf) inspired fusion of one variance-guided spatial pass. A local luminance variance proxy controls 3×3 weights with normal and relative depth rejection. Neighbors stop at tile edges, risking seams. No multiscale reconstruction. Shared RGB avoids one intermediate store and up to eight global neighbor fetches per pixel. Shared FP32 matches global exactly in these runs but has no reliable time benefit. Packing the guide saves 512 logical bytes/group and changes peaks (maximum difference .1432 DXR and .3204 Vulkan). Keep optional, no default changes.

## CPU feasibility

Kitchen 320×180 diagnostic rays, clang++ -O3, five fixed-order trials, median traversal ms excluding build. Each JSON cpu row is ms, overflow count, mismatched distances. Every four rows repeat the following order. Baseline median-split binary BVH, six triangles per leaf, left first, stack 64, 123.924 ms. All alternatives match its nearest distances within 1e-8, 32 baseline rays also checked against brute force. This fixed ray set has no zero direction components. No material, tie-ID or secondary-ray guarantee.

* #114 inverse triangle rows with edge fallback, +72 bytes/triangle, 190.251 ms. Reject.
* #113 four-entry stack with threaded overflow, 892,512 overflows, 116.446 ms. Binary proxy only, wide tree remains open.
* #112 threaded preorder escape, 114.684 ms. Both traversal candidates need comparison with production near-first BVH and reordered trials. No GPU AS change.

## Reproduction

Use the #124 Kitchen assets and reference, build rt_live_shader and rt_dxr plus the Vulkan probe in the existing preview builds. Run from repo root.

~~~powershell
$e='experiments/renderer-performance'
python "$e/screen114.py" out/newrr
python "$e/screen114.py" out/newfilter --filter
python "$e/live114.py"
clang++ -std=c++20 -O3 "$e/bvh114.cpp" -o out/bvh114.exe
out/bvh114.exe out/interiors/kitchen/kitchen.rt
~~~

Sub1 main 286f7942 unchanged during testing. Outstanding difference from the recorded 89be7251 has not been fully reviewed. No revision marker advanced.

## Temporal test

One 64-frame translation per setting after five warmups, DXR 1 spp --svgf-view versus --temporal-view, Vulkan 1 area/1 indirect --temporal-view with RT_VGF=2 versus undefined. The spatial pass filters the displayed result after history resolution. Reference above is a proxy across integrators. Arrival and paused MSE are measured at the reference pose, separated by 31 stationary traces and a view capture. Motion quality and flicker are unmeasured.

| API | Moving GPU P50 off → on ms | P95 | Arrival MSE | Paused MSE |
|---|---:|---:|---:|---:|
| DXR |4.957 → 5.578|5.940 → 6.401|.29886 → .21341|.23421 → .18916|
| Vulkan |8.570 → 8.618|14.917 → 20.569|.24850 → .22703|.22946 → .21930|

Quality option only. Large Vulkan tails prevent a stable throughput claim.
