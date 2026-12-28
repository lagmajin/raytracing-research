# Lateral camera paths with parallax

The eye translates along the camera right axis with fixed orientation and
projection. Unlike [film shift](room-film.md), the same pixel at a new eye
has a different ray. A thin occluder can appear anywhere on the new segment.
Neither matching the old triangle nor a small depth residual proves visibility.

This opt-in experiment remembers the last two distinct FP32 translations.
The only changing input is the translation. Equal keys regenerate the same
eye using the same arithmetic in each backend. There is no tolerance test,
no coordinate snapping and no cross-eye reprojection. All 8,294,400 primary
queries are skipped on a hit. A new or evicted key traces the whole image and
replaces the least recently used entry. The cache lasts one run, with immutable
geometry, material, light, lens, resolution, basis, seeds and sampling pattern.
This is useful for stereo or repeated poses, not for unseen viewpoints.
Do not use with animation, pupil sampling, temporal jitter or changing poses
outside the path. A path preflight in render_path bypasses allocation if
the cold path has no hits. For partial reuse it does not predict break-even.

* DXR roomstill caches two float4s per sample per eye (506.25 MiB total),
  retaining FP32 distance, shading normal, UV and bitwise material and face
  IDs. Triangle-only room profile, depth 3. A miss uses a sentinel.
* Vulkan roomopenings caches the edge-corrected hit, distance and
  barycentrics (253.125 MiB total). The optional mask variant also retains
  [fixed shadow decisions](room-fixed.md) for eligible samples at the
  first two vertices in the same storage. No color recycling. One indirect
  bounce. Each API has its own baseline. Integrators are not equivalent.

## Reproduction

Windows, MSVC 19.51 Release, RTX 4070 Ti. See [room setup](room-history.md).
Build rt_room_dxr and rt_dxr in build-stereo-dxr, rt_projected_vk and
rt_nri_vk_gbuffer_probe in build-hybrid-preview-vulkan. Run from the root.

    python experiments/renderer-performance/room_stereo.py
    python experiments/renderer-performance/check_room_stereo.py
    python experiments/renderer-performance/room_stereo_review.py

Use room_stereo.render_path('kitchen','vulkan',[-.032,.032,-.032]) or 'dxr'.
Offsets are scene units. DXR accepts --roomstereo, --roomstereo-ref or
--roomstereo-pair with --resident N. Vulkan uses --room-stereo with
--fixed-primary and stereoreuse.spv or stereomask.spv, or --room-openings
with roomopenings.spv for full tracing. Append =-.032,0,.032 to the
respective stereo flag to override the two default offsets. The Python
preflight is deliberately bypassed for forced cache experiments.

## Measurement

3840 x 2160 center rays, 2x2 linear reduction to 1920 x 1080 (4 spp
equivalent). Resident dispatch timestamps exclude loading, AS creation,
pipeline compilation, CPU waits, readback, reduction and display. Initial
fills are warmup for repeated poses. Sweep measurements include replacement
writes on every frame. Only the final HDR is compared in each launch.
Both eye endpoints are captured separately on alternating paths. Sweep
checks the last of six viewpoints. Every captured HDR hash matches its
independent full trace. This is finite evidence for these scenes only.

Following sub1 114, randomize order within the resident comparison (seed
114). DXR uses independent order draws per frame pair after three warmups,
41 and 42 pairs. Vulkan flips order in blocks of two batches, drops two
warmup pairs, then measures 12 pairs of batch means per run (5 and 6
dispatches). For the six-pose sweep use 42 DXR pairs or 12 Vulkan pairs
of six-dispatch averages. The sweep cycles through -0.032, -0.020, -0.008,
0.008, 0.020, 0.032. The Vulkan final unpaired capture is excluded.
Randomization does not guarantee stationarity. Separate launches sometimes
differed by more than 2x. Keep the slow samples. Vulkan percentiles are
of batch averages and cannot prove individual frame deadlines.

Times are medians in ms. Savings use the median paired reduction.
FPS is reciprocal median GPU time. The last column counts results at or
below 5 ms. Sweep rows force caching even though preflight would bypass it.

| Profile | Room | Full | Cache | Saved | FPS | Cache P95 | Within 5 ms |
|---|---|---:|---:|---:|---:|---:|---:|
| [dxr](measurements/room-stereo-dxr.json) | bathroom | 4.490 | 4.194 | +5.6% | 238.4 | 4.807 | 80/83 |
| [dxr](measurements/room-stereo-dxr.json) | kitchen | 3.841 | 3.619 | +5.5% | 276.3 | 4.239 | 83/83 |
| [vulkan](measurements/room-stereo-vulkan.json) | bathroom | 4.470 | 3.152 | +29.2% | 317.3 | 3.384 | 24/24 |
| [vulkan](measurements/room-stereo-vulkan.json) | kitchen | 5.628 | 5.038 | +10.9% | 198.5 | 5.264 | 7/24 |
| [mask](measurements/room-stereo-mask.json) | bathroom | 4.513 | 1.918 | +58.2% | 521.5 | 2.029 | 24/24 |
| [mask](measurements/room-stereo-mask.json) | kitchen | 5.740 | 2.028 | +64.9% | 493.2 | 2.143 | 24/24 |
| [dxr-sweep](measurements/room-stereo-dxr-sweep.json) | bathroom | 4.473 | 4.579 | -3.1% | 218.4 | 5.552 | 34/42 |
| [dxr-sweep](measurements/room-stereo-dxr-sweep.json) | kitchen | 3.793 | 3.978 | -3.6% | 251.4 | 4.780 | 41/42 |
| [mask-sweep](measurements/room-stereo-mask-sweep.json) | bathroom | 4.406 | 4.458 | -1.1% | 224.3 | 4.758 | 12/12 |
| [mask-sweep](measurements/room-stereo-mask-sweep.json) | kitchen | 5.653 | 5.785 | -2.2% | 172.8 | 6.036 | 0/12 |

Keep both paths optional. Primary reuse alone did not consistently meet
the 5 ms goal in Vulkan Kitchen. The two-vertex mask provided the largest
gain on repeated views. For a six-view cycle the two-entry cache thrashes
and forced writes lose time on both APIs. Prefer full tracing there.
Even the full-trace Vulkan Kitchen sweep misses 5 ms. No claim of 200 FPS
for arbitrary camera motion or presentation.
