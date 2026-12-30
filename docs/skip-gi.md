# Skipping diffuse continuations before traversal

Follow-up to [completed-path resampling](path-study.md). Background:
[ReSTIR GI](https://research.nvidia.com/publication/2021-06_restir-gi-path-resampling-real-time-path-tracing)
and [RTXDI GI design](https://github.com/NVIDIA-RTX/RTXDI/blob/fdbd9b36dc55827b67a03f926e78cfad9b1c1c57/Doc/RestirGI.md).
These are independent experiments with weighted reservoirs of indirect
contributions. No SDK source imported. RTXDI uses the NVIDIA RTX SDKs
license. The source check found no new RTXDI or RTXPT commit. Project
issue 97 and sub1 issue 22 / 654c8c0 unchanged.

## What is skipped

The previous experiment performed all fresh traces and then reconnected
a path, sometimes adding a visibility query. Here every pixel keeps its own
reservoir for one block of four samples within a single static draw. Gather
the first three completed indirect contributions by subtracting the direct
prefix captured immediately before the first secondary intersection. Treat
RGB as already multiplied by the primary response. Select a candidate with
weight 0.01 plus its linear luminance. Accumulate total weight and retain
the selected RGB in FP16. Reject large or inconsistent pilot values and
black selected paths. Require a plain diffuse primary, matching primitive
and geometric agreement. At the fourth sample, if eligible, add the selected
RGB multiplied by total weight divided by three times its target. Cancel
the continuation before wfSaveRay. The ordinary shadow queue still shades
the primary and a missing continuation also suppresses later bounces.

With exact weights, unrestricted weighted replacement and a fixed triple,
the conditional expectation of the corrected reservoir is the triple's
mean. This does not make the substituted fourth sample independent or
unbiased under selection. The gate depends on the data. Visibility can
change between sample positions, especially near occlusion boundaries.
No borrowed secondary vertex, extra visibility ray, temporal reprojection
or previous-frame memory. The fourth direction is still generated and
primary BSDF work still occurs. Insufficient or invalid history falls
back to tracing. No per-scene constants.

| Mode | Extra float4 planes | Logical MiB at 1080p | DXR Junkshop state bytes |
|---|---:|---:|---:|
| base | 0 | 0 | 364969984 |
| reservoir (previous) | 7 | 221.48 | 597229568 |
| reuse | 3 | 94.92 | 464519168 |
| thin | 1 | 31.64 | 398196736 |

Reuse checks squared displacement up to 0.000025 and normal cosine at
least .999. Thin uses the existing first-hit normal/depth guide and
requires absolute normal cosine at least .999 and distance difference
at most .003. The current sample's spare fourth channel stores the direct
prefix as three 10-bit square-root codes within a positive normal float.
Values outside [0,1] disable that pilot. This quantization affects the
history only. The two variants also differ in their dark cutoffs, so
the timing difference cannot be attributed solely to memory traffic.
State bytes include allocator alignment, not total process VRAM.

## Reproduction

Use the Release builds, shader tools and scenes in [the earlier study](path-study.md).
Generate the adaptive reference set first if absent.

    python tools/bench_path_study.py --build-only
    python tools/bench_path_study.py --retire
    python tools/bench_skip_gi.py
    python tools/bench_skip_gi.py --variant thin
    python tools/render.py out/interiors/kitchen/kitchen.rt out/thin.pfm --backend vulkan --path-study thin --spp 4 --depth 4

Windows, RTX 4070 Ti 621.47, 1920x1080, 4 spp cap, depth 4.
Same research materials and adaptive settings throughout. No Studio NTC,
glass extension, LUT or indirect filter. Linear RGB RMSE uses the previous
same-API base 32 spp cap with overlapping sequences. It is not ground truth.
Every new base was checked against the archived 4 spp image for exact
equality. A separate diagnostic build counts logical primary, secondary
(including deeper bounces and diffusion probes) and shadow queries at
the Wavefront call sites. These are not hardware traversal counters.
The three channels of the diagnostic PFM are summed independently of
beauty timing. Counter storage adds one plane in diagnostic runs only.
All primary totals were 8,294,400.

Kitchen times are single-launch GPU dispatch/workload timings. Junkshop
uses the median of seven resident trace requests after two warmups,
with one final untimed readback. Two launches per mode, in opposite
order, midpoint reported. Compare within each paired experiment.

## Results

Each time and error cell lists base / candidate. The savings columns are
absolute reductions from the paired base. Normal denotes Junkshop normal.rt.

| Scene and API | Mode | Secondary saved | Shadows saved | GPU ms | Linear RMSE |
|---|---|---:|---:|---:|---:|
| kitchen dxr | reuse | 269270 | 140200 | 60.020 / 63.351 | 0.3059445 / 0.3064903 |
| normal dxr | reuse | 18234 | 9204 | 131.896 / 132.868 | 0.1118026 / 0.1118110 |
| kitchen vulkan | reuse | 270708 | 140933 | 252.267 / 265.433 | 0.2998025 / 0.3002587 |
| normal vulkan | reuse | 18238 | 9204 | 110.453 / 108.662 | 0.1117997 / 0.1118082 |
| kitchen dxr | thin | 168832 | 88488 | 57.036 / 58.434 | 0.3059445 / 0.3063657 |
| normal dxr | thin | 1775 | 1037 | 133.343 / 134.112 | 0.1118026 / 0.1118062 |
| kitchen vulkan | thin | 169868 | 88944 | 238.350 / 245.800 | 0.2998025 / 0.3001386 |
| normal vulkan | thin | 1762 | 1032 | 110.656 / 109.574 | 0.1117997 / 0.1118033 |

[Raw timings and totals](measurements/skip-gi.json). Kitchen reduced
secondary queries by 1.16-1.17% in reuse mode and about 0.73% in thin.
The former 7-plane RMSE of .352848 (DXR) / .350317 (Vulkan) fell to
.306366 / .300139 in thin. This leaves about 0.14% / 0.11% excess RMSE
over tracing. Filtering can propagate a change beyond the skipped pixel.
The largest absolute Kitchen changes were still 11.41 / 7.41 linear units.
No Kitchen or DXR speed win. Eliminating a small number of divergent rays
did not repay history traffic and classification across the whole image.
Junkshop thin eliminated only about 0.012% of secondary rays. Its Vulkan
timing win reversed in the second pair. Do not infer a cost per ray from
these data. No automatic selection or change to production defaults.

For Vulkan Junkshop reuse we repeated two additional resident launches
per variant, reversing the initial order. Base / reuse medians were
113.207360 / 110.224064 and 109.291680 / 109.955424 ms. All four extra
output images equalled their original same-mode results exactly. Across
four launches per mode the median of medians was 110.453 / 109.795 ms
(0.60% shorter). Three pairs favored reuse, one did not. Keep reuse
available as an opt-in approximation on Vulkan, with no claim of a
statistically established speedup. Thin is the lower-memory alternative.
