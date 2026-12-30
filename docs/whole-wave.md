# Whole-wave filtering, two blockers and a 4D sampling pilot

[Previous experiment and fixture setup](packet-filter.md) · [Measurements](measurements/whole-wave.json)

Windows, RTX 4070 Ti 621.47, Release, Agility SDK preview 722,
Vulkan 1.2 shader target. Build dxr_cluster_shader, rt_dxr_agility and
rt_nri_vk_gbuffer_probe. Use the fixtures described in the previous experiment.

```
python experiments/renderer-performance/packet_checks.py
python experiments/renderer-performance/material_order.py --packets --whole-wave
python experiments/renderer-performance/material_order.py --packets --whole-wave --vk --hot-cuts
python experiments/renderer-performance/temporal_z.py --nile-path
```

## Filtering

DXR --clas-wavefilter groups identical UV, layer and LOD bit patterns with
WaveMatch, then broadcasts one native filtered sample per group. It preserves
hardware interpolation but cannot merge nearby distinct UVs. Vulkan
RT_WAVE_FILTER groups each of four tap positions by atlas address over
the active subgroup. It does not merge across different tap positions.
RT_FILTER_PARTITION=1 requests the NV partition extension on the plain
interactive path. The probe checks extension, compute, ballot and shuffle
support. Use the ordinary shader when unavailable. DXIL dump confirmed
waveMatch.v4i32 and SPIR-V disassembly showed partition and shuffle.
These checks do not show physical load counts or GPU stalls.

On 512 aligned tabletop footprints the CPU logical load counts per pixel
for paired vs subgroup taps were 4 vs 4 at 1×, 3.031 vs 1.429 at 2×,
2.512 vs 0.607 at 4× and 2.248 vs 0.333 at 8× magnification. This
idealized workload does not predict Kitchen surface coverage.

## Occlusion

Dual keeps a frequent blocker and a second distinct face per invocation.
A positive retest reinforces the candidate. All rays with no witness take
the ordinary hardware path. DXR --clas-dual uses the point tests only.
VK16 compares one vs two projected blockers with 16 primary area draws.
OR only fully certified quadrant masks. Combining individual corners from
different blockers could certify a cell containing a visible gap.
Guards, opaque-only scope and numerical limitations from the earlier
experiment still apply. No new per-pixel buffers.

## Resident results

Three process runs in alternating order. Kitchen 1080p, dynamic and tiled
512². DXR depth 4 and 2 spp, moving spheres, 16 frames with AS updates.
Vulkan depth 4, two indirect paths and two area draws unless VK16, two
prebuilt quad poses, 18 traces. Discard two timings. Median of process GPU
medians, P95s, mean wall times and local usage peaks (DXGI or Vulkan memory
budget). Startup and output excluded. Compare within each backend.
Maximum changed pixels and RMSE on linear PFM checks (DXR final frame,
Vulkan one Kitchen view or both poses with count summed and worst RMSE).
First DXR run's shadow counter. No full sequence identity claim.

API|Scene|Mode|GPU ms|P95 ms|Wall ms|MiB|Changed|RMSE|Queries
---|---|---|---:|---:|---:|---:|---:|---:|---:
|Vulkan|dynamic|base|0.3541|0.3611|0.4364|117.67|0|0|-|
|Vulkan|dynamic|srdh|0.3840|0.3885|0.4883|117.67|0|0|-|
|Vulkan|dynamic|dual|0.4117|0.6511|0.5440|119.11|0|0|-|
|Vulkan|dynamic|wavefilter|0.4164|0.7421|0.5665|103.61|0|0|-|
|Vulkan|tiled|base|0.3778|0.3825|0.5226|125.29|0|0|-|
|Vulkan|tiled|srdh|0.4078|0.7107|0.5633|125.29|0|0|-|
|Vulkan|tiled|dual|0.4426|0.6694|0.5827|126.73|0|0|-|
|Vulkan|tiled|wavefilter|0.4283|0.6451|0.5521|111.23|0|0|-|
|Vulkan|kitchen|base|14.7082|26.7822|18.6869|1142.36|0|0|-|
|Vulkan|kitchen|srdh|18.4415|25.0707|18.8790|1136.73|0|0|-|
|Vulkan|kitchen|dual|15.1124|30.4466|19.7986|1136.73|0|0|-|
|Vulkan|kitchen|wavefilter|15.9698|29.4486|19.9720|1126.92|0|0|-|
|VK16|dynamic|base|0.5973|0.9364|0.7758|117.67|0|0|-|
|VK16|dynamic|srdh|0.7032|0.9613|0.8581|117.67|0|0|-|
|VK16|dynamic|dual|0.8719|1.3270|1.1073|119.11|0|0|-|
|VK16|tiled|base|0.6246|0.8805|0.7883|125.29|0|0|-|
|VK16|tiled|srdh|0.7372|1.0912|0.9406|125.29|0|0|-|
|VK16|tiled|dual|0.9448|1.3796|1.1572|126.73|0|0|-|
|VK16|kitchen|base|20.6156|35.3771|23.4326|1142.36|0|0|-|
|VK16|kitchen|srdh|20.7283|21.7782|20.4095|1136.73|0|0|-|
|VK16|kitchen|dual|21.3985|25.1311|22.8490|1136.73|0|0|-|
|DXR|dynamic|base|1.5048|2.0116|1.7858|90.09|0|0|936722|
|DXR|dynamic|srdh|1.4551|1.8089|1.6909|90.09|0|0|936722|
|DXR|dynamic|dual|1.4746|1.8379|1.6998|90.15|0|0|936722|
|DXR|dynamic|wavefilter|1.4950|1.9665|1.7394|90.09|0|0|936722|
|DXR|tiled|base|1.5258|1.8657|1.7743|90.69|0|0|926590|
|DXR|tiled|srdh|1.5217|2.0014|1.7611|90.69|0|0|926437|
|DXR|tiled|dual|1.5124|2.1800|1.7908|90.75|0|0|926360|
|DXR|tiled|wavefilter|1.5201|2.1605|1.7868|90.69|0|0|926590|
|DXR|kitchen|base|16.9692|18.0635|17.0129|658.44|0|0|5261949|
|DXR|kitchen|srdh|18.6644|20.5196|19.0770|658.44|0|0|5170098|
|DXR|kitchen|dual|18.9102|19.9472|18.9315|658.44|0|0|5101184|
|DXR|kitchen|wavefilter|16.0619|17.1694|16.4912|658.44|0|0|5261949|

## In-session and repeat checks

All stored image checks above matched base, including DXR filtering.
This is empirical, not an interval proof. DXR dual reduces Kitchen hardware
shadow queries from 5,261,949 to 5,101,184 (3.06%) but takes longer.
Neither dynamic scene exercises Kitchen albedo. Do not infer filtering
throughput from those differences. Differences in heap budgets are not a
guaranteed saving. Retain existing renderer defaults.

Vulkan alternating Kitchen variants in one resident session, base / single /
dual, 24 repetitions per slot then 12 validation pairs. At two draws, GPU
medians 13.9897 / 13.4940 / 14.0422 ms. Single passed the additional
13.7199 vs 13.2829 ms comparison. At 16 draws single and dual include the
projected mask. Medians 20.1243 / 18.8931 / 21.3924 ms. Validation
19.1504 vs 18.6877 ms missed the required 3% reduction, retaining base.
The 16-draw baseline here differs from the earlier SRDH-only comparison.
The independent process and paired results illustrate run-to-run jitter.

DXR Kitchen validation alternates process order for four additional
pairs. Require exact images, 3% median improvement, at most 10% P95 and
3% wall regression, and at most 5 MiB extra in both rounds. Apply only
to the local benchmark replay. A speed difference is not proof that
an identical sample was actually shared in a particular wave.

* base: median 16.3110, p95 17.9008, wall_per_frame 16.6552, mib 658.4414

* wavefilter: median 16.5430, p95 17.9648, wall_per_frame 16.8831, mib 658.4414

Selected base for replay.

## Two interleaved grid elements

Vulkan only. [NILE](https://research.nvidia.com/labs/rtr/publication/ahmed2026nile/)
inspired this restricted 4D experiment. A scalar frame/sample index drives
two Sobol coordinates. Each indexes a local 2D grid with diagonal pairs,
translated independently per pixel and domain. The first element supplies
primary rectangular emitter coordinates. The second drives the first
non-delta BSDF at depth zero. Later bounces, discrete light selection and
lens coordinates are unchanged. This is not a full all-bounce NILE sampler.

The CPU check verifies dyadic index coverage through 4096 samples and
untranslated four-dimensional grid coverage at 16, 256 and 4096 samples.
This guarantees neither a low image error nor coverage under nonlinear
transport. Same [temporal measurement setup](temporal-z.md), static Kitchen,
16 frames against 64 separate four-draw frames. GPU timestamps are from
another 24 resident traces. One timing run per mode. Draws are per primary
emitter and indirect path counts, not full camera spp. Mode 0 baseline,
3 light grid only, 4 both grids. Block MSE uses 4×4 residual means.

Draws|Mode|GPU ms|P95 ms|4-frame MSE|16-frame MSE|16-frame block MSE
---|---|---|---|---|---|---
|1|0|7.5492|27.5060|3.14156691|0.25314724|0.01583661|
|1|3|8.0206|20.3631|3.14085080|0.25447629|0.01590355|
|1|4|7.6175|38.5791|0.11310131|0.08617876|0.00538844|
|2|0|13.9293|15.2203|0.82247079|0.07406792|0.00463918|
|2|3|13.0663|42.7152|0.82265612|0.07422871|0.00464761|
|2|4|13.1708|53.5347|0.10182431|0.02796972|0.00176275|
|4|0|26.6508|29.1552|0.26713434|0.02870435|0.00179714|
|4|3|23.9388|26.5228|0.26978571|0.02951244|0.00185192|
|4|4|22.9844|59.7376|0.04093310|0.01473343|0.00092194|

Sub1 654c8c08 (Strassen matrix product) has no directly applicable shader result.

## Sensitivity to rare paths

Run `python experiments/renderer-performance/temporal_z.py --confirm`
after --nile-path. The same held-out reference is retained. Seed 87173
changes light and walk scrambles. Run mode 4 before mode 0. Trim by
discarding the largest 0.1% of pixel RGB mean squared residuals independently
for each output. No trimming in renderer or untrimmed measurements.

Draws|Mode|GPU ms|P95 ms|16-frame MSE|Trimmed MSE|MAE|log1p MSE
---|---|---|---|---|---|---|---
|1|4|7.4077|8.0762|0.11510186|0.02134297|0.07353434|0.00883742|
|1|0|7.2203|7.9987|0.27340537|0.02087218|0.07252051|0.00854092|
|2|4|12.1970|13.5527|0.02417257|0.01012970|0.05396949|0.00482910|
|2|0|14.8491|36.9404|0.08091187|0.01061412|0.05511853|0.00500244|

At one draw, trimming reverses the MSE ranking. At two, trimmed MSE
falls 4.56% and MAE falls 2.08%. The much larger untrimmed reduction
is dominated by rare high errors. This does not establish an equal-quality
speedup. Keep the grid experimental because of P95 spikes, limited seeds
and the single view. DXR WaveMatch also missed the validation gate (16.3110
vs 16.5430 ms). Existing session gates remain in place.
