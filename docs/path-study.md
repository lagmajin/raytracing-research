# Local Wavefront path separation and indirect path resampling

## Scope and sources

[Execution coherency](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2026/EECS-2026-204.html)
motivated testing divergence at the intersection / material boundary.
[RTXPT](https://github.com/NVIDIA-RTX/RTXPT/blob/303b408ab81790a5051abd7573830b7a4112eb8e/Docs/Design.md)
describes delta continuations before general shading. The existing renderer
already sorts hits by material. Here the eligible mirror or dielectric
continuation is evaluated immediately after intersection. Its owner does
not write the two float4 hit records or join the material queue. This saves
32 logical bytes of hit stores and 32 of subsequent reads per bypass,
before cache effects. Material lookup moves earlier and failed classification
can repeat it. Depth, RNG dimension, throughput and ray offset follow the
local tracer. No hardware SER, layer decomposition, reusable primary visibility
buffer or claim of bitwise equivalence across compilers.

[ReSTIR GI](https://research.nvidia.com/publication/2021-06_restir-gi-path-resampling-real-time-path-tracing)
and [RTXDI](https://github.com/NVIDIA-RTX/RTXDI/blob/fdbd9b36dc55827b67a03f926e78cfad9b1c1c57/Doc/RestirGI.md)
motivated storing the reflected contribution from a diffuse second vertex.
Both NVIDIA repositories use the NVIDIA RTX SDKs license. We read their
design documents and wrote independent HLSL/GLSL code. No SDK linked.

* **base** compiles the same local path tracer without either change.
* **split** separates eligible delta hits as described above.
* **gi** is a preliminary two-candidate spatial experiment. An adjacent
  lane proposes a secondary hit. A reflectance proxy and cosine area ratio
  drive selection before tracing the remaining suffix. **both** adds split.
* **reservoir** instead accumulates actual indirect radiance separately.
  At sample retirement each eligible diffuse receiver merges its fresh path,
  a horizontal neighbor's fresh path and its own prior reservoir. Current
  sample records remain immutable during this pass. Negative/positive
  sample tags distinguish proposed and confirmed diffuse pairs. History
  carries at most three effective prior candidates and resets on every draw.
  **hybrid** adds split. Seven additional float4 planes cost 221.48 MiB at
  full HD, excluding allocation alignment. No reprojection across frames.

For each shifted candidate the Jacobian is the ratio of projected geometry
terms at the new and old receiver. The target is luminance after receiver
throughput adjustment. Selection weight includes the Jacobian and candidate
multiplicity. Normalize by total multiplicity and selected target. Reject
near coincidences, receiver displacement above .015 scene units, normal
cosines below .995 and Jacobians outside [0.8,1.25]. Recheck the selected
connection against scene geometry. Failed visibility retains the original
sample. Support restrictions, directional approximation and this fallback
can bias both variants. No payment in saved secondary intersections is
assumed. This experiment tests quality per unit time including new shadow
queries, memory traffic and queue costs.

## Reproduction

Windows RTX 4070 Ti, driver 621.47. Build Release rt_dxr and
rt_nri_vk_gbuffer_probe in the default build-hybrid-preview-dxr and
build-hybrid-preview-vulkan directories. DXC and glslangValidator must
be on PATH. The opt-in shader compiler writes distinct files alongside
the normal shaders. Re-run it after shader edits.

    python tools/bench_path_study.py --build
    python tools/bench_path_study.py --retire
    python tools/bench_path_study.py --retire --resident --rounds 1 --scenes out/interiors/studio/normal.rt
    python tools/render.py out/interiors/kitchen/kitchen.rt out/test.pfm --backend dxr --path-study split --spp 4 --depth 4

The CLI selects the adaptive study path. Compare against --path-study base.
Only local Wavefront beauty is supported. No scene-name correction.
Kitchen uses out/interiors/kitchen/kitchen.rt. Junkshop uses normal.rt
plus native .wfl and strand geometry. The research set omits Studio NTC,
the rough glass extension, fiber LUT and indirect filter across all variants
and references. This baseline differs from production rendering.

1920x1080, depth 4, 4 spp vs same-API base at 32 spp. Adaptive settings are
sample ceilings and the reference can retire early. DXR seed 42 and Vulkan
internal sequence overlap their references. Linear RGB RMSE measures agreement
with a finite, correlated reference. The supplementary display metric uses
exposure 0, Reinhard, sRGB and integer rounding. No denoiser outside the
renderer. DXR gpu_dispatch_ms and Vulkan workload_ms exclude startup and
file output and have different scope. Compare within each row. Two separate
launches per variant in forward and reverse order. The reported midpoint
of two trials is sensitive to contention. Resident timings below are separate.

## Preliminary spatial proxy

Kitchen uses fixed samples in this first series. Junkshop uses adaptive
sampling throughout. Times in ms, followed by base and spatial RMSE.

| Scene / API | Base | Split | Spatial | Both | Base RMSE | Spatial RMSE |
|---|---:|---:|---:|---:|---:|---:|
| Kitchen DXR | 57.49 | 57.20 | 57.32 | 58.12 | 1.00984 | 1.04125 |
| Kitchen Vulkan | 231.18 | 264.89 | 260.94 | 238.31 | 1.01051 | 1.03948 |
| Junkshop DXR | 123.93 | 97.93 | 98.86 | 115.68 | .111803 | .111808 |
| Junkshop Vulkan | 106.33 | 111.26 | 132.51 | 127.64 | .111800 | .111803 |

The early proxy worsened reference error on all four pairs. Kitchen changed
by up to 271.4 linear units against the four-sample control. The apparently
large DXR Junkshop speed gain also needs replication with a warm device.

## Completed indirect paths

Adaptive mode on both scenes. The high-sample reference now also uses
the adaptive path. Do not compare absolute Kitchen error to the fixed
sample table.

| Scene / API | Base ms | Split ms | Reservoir ms | Hybrid ms | Base RMSE | Reservoir RMSE |
|---|---:|---:|---:|---:|---:|---:|
| Kitchen DXR | 57.29 | 57.67 | 62.18 | 60.78 | .305944 | .352848 |
| Kitchen Vulkan | 228.46 | 241.02 | 227.79 | 239.93 | .299803 | .350317 |
| Junkshop DXR | 125.87 | 122.25 | 122.35 | 229.00 | .111803 | .111130 |
| Junkshop Vulkan | 113.22 | 117.59 | 120.41 | 116.47 | .111800 | .111125 |

On Kitchen, completed-path reuse worsened linear error by 15-17% and
display error also increased. The difference from the control can exceed
131 linear units. The small timing gain on Vulkan does not justify this.
On Junkshop linear RMSE fell by about 0.6% with completed paths, yet the
peak change relative to the four-sample control was about 23.5 linear units.
Small mean improvements do not guarantee unchanged highlights.
For split alone, Vulkan matched both controls exactly. DXR changed 5,891
Kitchen pixels and 4,271 Junkshop pixels with peak absolute changes below
.00271. The split shader preserves the analytical branch formula, not its
exact finite-precision compilation.

## Resident Junkshop

Per configuration, one renderer process, two warm-up traces, seven timed
trace-only requests and a separate final image for validation. No per-frame
readback in the timed group. Each configuration has its own launch so
clock and external load changes can still affect the comparison. Kitchen
local Wavefront does not support this Studio service protocol.

| API | Base ms | Split ms | Reservoir ms | Hybrid ms |
|---|---:|---:|---:|---:|
| DXR | 136.449 | 134.867 | 133.983 | 138.303 |
| Vulkan | 103.537 | 102.708 | 107.802 | 109.906 |

[Per-run times, changed pixels, max absolute difference, signed mean
and RMSE](measurements/path-study.json). The resident DXR state allocation
rose from 364,969,984 to 597,229,568 bytes for the reservoir. This is
allocation size, not peak VRAM. The 7-frame median suggests small split
savings in both APIs. The separate launches do not establish a stable
speedup. Prefer split as an opt-in Junkshop experiment. DXR reservoir
is an opt-in quality candidate only when the memory and local errors are
acceptable. Vulkan reservoir and both combined modes remain research-only.
No automatic enabling and no scene-specific dispatch rule.

Additional DXR CLI PNG validation at 4 spp against base found five changed
pixels (peak one code) on Kitchen and two (peak five) on Junkshop for
split. Reservoir changed 1,552,099 and 477,112 pixels respectively with
peaks of 251 and 178 codes. This is a control difference, not a measurement
of ground truth. No claim of temporal stability or equal-time convergence.
Sub1 main 654c8c0 and issues sub1 #22 and project #97 showed no new relevant
update during this experiment. Other pending source changes were not
advanced in the manifest.

[Early diffuse termination](skip-gi.md) tests skipping the fourth
continuation with compact per-pixel history, including query counts.
