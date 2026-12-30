# Ray Studio research integration

[Inventory](studio-inventory.md) covers literal RT_ switches in tracked source,
scripts and research documents. It is a discovery index, not a list of proven
optimizations. CPU columns are based on file location and include shared
host code. Historical branches, nonliteral switches, issues and external
experiments are outside the scan.

## Integration boundary

|Family|CPU|DXR and Vulkan|
|---|---|---|
|General scene preparation and existing materials|existing|existing|
|Single-pass light and transport capture|original CPU path|original capture shaders, no budget roulette|
|Standard global beauty|not applicable|original queue plus segment and cost variants|
|Studio beauty with .wfl|unsupported|quality RGB atlas, glass, normal maps, LUT and indirect filter retained for both variants|
|Resident budget shaders|not applicable|Studio only, standard experiments use offline commands|
|Local GI and path decomposition|not ported|10 isolated routes, separate optional shader build|
|Studio sampling and reuse|not ported|8 exclusive custom routes, including guarded area and compact EARS|
|Previous experimental AS layouts, SER, neural caches, temporal GI and hybrid studies|no new wiring|remain separate research paths|

The common policy is in tools/studio_profiles.py. A project's profile and
custom route participate in session identity. Custom does not combine multiple
owners of one history layout. The CLI and GUI share command construction.
Production is unchanged. Reference still uses the existing renderer and
is not a ground truth integrator. Balanced is deliberately narrow. On a
single NVIDIA device reported as RTX 4070 Ti / 621.47, DXR Studio at
1920x1080, 4 spp per batch and depth 4 uses segment. Other cases keep base.
This is a rule based on one Studio input, not learned calibration. Device
detection via nvidia-smi cannot verify which adapter a hybrid system selects.
No filename-dependent settings. See [usage](../apps/ray_studio/README.md#paths).

## Paired offline measurements

Windows Release, RTX 4070 Ti 621.47. Kitchen, Classroom (room.rt) and
Junkshop (normal.rt) at 1920x1080, depth 4, seed 42, 4 spp requested.
Before = one launch before integration at 75309cb. A/B = post-integration
launches in production/preview/interactive order and reverse. Times are
native GPU timestamps (DXR gpu_dispatch_ms, Vulkan workload_ms). The
wall column is mean seconds for native process launch through PFM save,
excluding GUI and Python image loading. No simultaneous renderer launches.
The harness calls the same offline command builder as Ray Studio.
The base image matched the original in all six cases. Every repeat
matched its first same-profile image. RMSE and peak are linear differences
from original, not error against a converged render. No equal-quality claim.

|API/scene|Profile|Before ms|A ms|B ms|Mean ms|Wall s|RMSE|Peak|
|---|---|---:|---:|---:|---:|---:|---:|---:|
|dxr-kitchen|production|61.70|62.94|72.34|67.64|2.57|0.0000000|0.00000|
|dxr-kitchen|interactive|61.70|58.14|60.70|59.42|2.55|0.0001626|0.00265|
|dxr-kitchen|preview|61.70|57.49|59.46|58.47|2.47|0.0035274|3.34933|
|dxr-room|production|64.23|70.78|70.63|70.71|3.02|0.0000000|0.00000|
|dxr-room|interactive|64.23|69.97|84.43|77.20|3.54|0.0002679|0.00323|
|dxr-room|preview|64.23|67.38|61.71|64.54|3.25|0.0015093|0.11525|
|dxr-normal|production|283.36|221.92|98.54|160.23|3.44|0.0000000|0.00000|
|dxr-normal|interactive|283.36|142.11|93.21|117.66|3.32|0.0008108|1.09871|
|dxr-normal|preview|283.36|95.93|223.14|159.54|3.43|0.0015614|2.60957|
|vulkan-kitchen|production|229.71|334.17|299.47|316.82|8.14|0.0000000|0.00000|
|vulkan-kitchen|interactive|229.71|241.48|243.10|242.29|8.55|0.0001627|0.00265|
|vulkan-kitchen|preview|229.71|216.95|228.09|222.52|8.13|0.0046915|4.64134|
|vulkan-room|production|183.17|145.77|188.12|166.95|6.79|0.0000000|0.00000|
|vulkan-room|interactive|183.17|154.60|143.46|149.03|7.20|0.0002679|0.00323|
|vulkan-room|preview|183.17|145.99|134.49|140.24|6.97|0.0015093|0.11525|
|vulkan-normal|production|115.34|119.04|108.06|113.55|7.73|0.0000000|0.00000|
|vulkan-normal|interactive|115.34|178.92|111.26|145.09|7.29|0.0008062|1.10071|
|vulkan-normal|preview|115.34|106.77|194.72|150.75|7.12|0.0015671|2.61181|

Kitchen preview won both post-build pairs on both APIs, but Vulkan
production varied enough to exceed the single pre-build time by 30% or
more. On Classroom only the DXR preview won both, and its process wall
time rose. Junkshop DXR preview swung from 95.93 to 223.14 ms. Retain
explicit preview and interactive controls, no default speed claim.
DXR Junkshop segment won both pairs with lower RMSE than cost, motivating
the limited Balanced rule. Local changes can exceed one HDR unit even there.

Rejected integration: forcing adaptive local queues on standard content
changed the estimator and filter together with roulette. Kitchen DXR
segment RMSE versus production was 1.075005 with that route and 0.000163
after preserving global dispatch. Classroom DXR went from 0.684525 to
0.000268. This measures the whole change of route, not a single filter.

## Reproduce

Build rt_path_wave_dxr, rt_dxr, rt_path_wave_vk and rt_nri_vk_gbuffer_probe
in the default preview build folders. Then use the following commands.

~~~powershell
python tools/bench_path_study.py --build-only
python tools/bench_studio_profiles.py --profiles production preview interactive --rounds 2 --out out/profile-replay
python apps/ray_studio/check.py
python apps/ray_studio/check_profiles.py
python apps/ray_studio/check_gpu.py dxr
python apps/ray_studio/check_gpu.py vulkan
python apps/ray_studio/check_routes.py dxr out/interiors/studio/normal.rt
python apps/ray_studio/check_routes.py vulkan out/interiors/studio/normal.rt
~~~

Project #97 and sub1 #22 remained latest, sub1 654c8c0 unchanged.
No new reference implementations imported. Existing study sidecars can
be rebuilt separately. The new global and quality variants are CMake
outputs. Do not remove the legacy study command: its feature ablation
is necessary for reproducing older measurements.

Checks passed on both APIs: all ten local routes on softbox (480x285)
and all eight Studio-only routes on Junkshop (480x270), 12 spp with
finite nonzero output. These are launch checks only. Full HD Junkshop
resident preview produced finite frames. Softbox AOV recomposition
maximum linear error was 4.77e-7 DXR and 3.58e-7 Vulkan. CPU progressive,
camera, material, Light Mix and EXR smoke tests passed, as did the Tk
profile and selection checks. Full test suite and long sessions untested.
