# Static Vulkan shadow panels

Same RTX 4070 Ti, Release build, fixed view, single secondary bounce and
3840x2160 rays reduced to 1920x1080 (4 spp) as [room-still](room-still.md).
Build rt_projected_vk and rt_nri_vk_gbuffer_probe. Run
`python experiments/renderer-performance/room_history.py kitchen vulkan --panels --train --exact`
and repeat with bathroom. Omit --train for cache hits. Optional --max-reuse N
limits cached launches, inspired by sub1 107. It does not detect all changes
or implement the paper's cost guarantee. Expiry can be expensive.

The selector scans adjacent triangles for a shared diagonal and a near
rectangle normal to X. It selects at most one per non-photometric light
using area/distance squared, packing bounds in unused light lanes. Only for
these static opaque room shaders. In real arithmetic a ray crossing the
interior of the entire thickness slab must intersect the joined triangles.
Guard bands cover edge, thickness and grazing uncertainty heuristically.
No hardware finite precision proof. Fallback is normal traversal. The
candidate also uses roomstill primary hits and 32-group strips, so this
comparison measures the combination. No general transparent mesh support.

[Raw results](measurements/room-panels.json). ABBA medians of warmed GPU
batch times, then independent interleaved validation using room_shutter.native
with roomhq, repeats=6, batches=21, paired=True, ray_only=True, still=True,
panels=True, variant=roomprofile (Kitchen) or roomtrim (Bathroom).
Discard two warmups and final unpaired capture, 18 pairs. No display,
readback, scene build or process launch in GPU times.

|Scene|Panels / CPU scan ms|ABBA ms A to B|Paired medians ms A to B|B wins|Decision|
|---|---|---|---|---|---|
|Kitchen|3 / 34.19|6.748 to 6.065|6.699 to 5.965|18|B|
|Bathroom|0 / 13.60|4.201 to 4.514|3.937 to 4.461|0|A|

Both linear HDR hashes matched within each scene. Zero display changes.
Kitchen saves 10.96% by paired medians, about 47 frames to cover the scan
alone. ABBA subprocess time 29.18 s corresponds to ~42,732 frames at
the training delta. One cached Kitchen launch reported 7.343 ms, Bathroom
3.941 ms. No stable 200 fps claim. Keep opt-in. Reversing shadow rays
in a separate Kitchen pilot changed 171 display pixels, rejected.

[Executable statistics](measurements/room-panels-stats.json) vs roomstill
show Kitchen registers 72 to 80, shared bytes 6928 to 8464. No SASS
representations. Stack zero and a suspicious local size near 2^36 do
not establish whether spills changed. No DXR panel changes.

### Selected-path monitoring

Sub1 108 motivates observing the cached shader on reuse. Report warm_ms
and relative_to_training using the same median after discarding two timings.
No timing is imputed for the unselected shader and no transfer guarantee
is assumed. After retraining, Kitchen Vulkan measured 6.340 ms vs 6.153
(+3.0%), Bathroom DXR still 4.687 vs 4.229 (+10.8%). Both reused their
own validated HDR hash. Single launches do not establish persistent drift.

### One shadow query site instead of two

Build rt_projected_vk and run
`python experiments/renderer-performance/room_query.py`.
[Second series](measurements/room-query.json) compares roompanels and
roomquery on both scenes, even where the policy would not select panels.
Same device and static preview as above. 22 resident pairs after two
warmups, six frames per batch. Separate final image and statistics runs.
Both images matched their linear HDR baseline exactly on both series.

The RT_SHARED_QUERY experiment selects opacity and endpoint distances at
initialization. Short segments still use the candidate loop. Do not simply
discard them even though a Kitchen pilot showed no changed pixels.
spirv-val passed on both Vulkan 1.2 modules. spirv-dis counted 7 to 6
OpRayQueryInitializeKHR sites and 7 to 6 OpRayQueryProceedKHR sites.
This removes no dynamic rays. Driver executable sizes in bytes:

| Scene | Binary | Shared memory | First medians ms | Repeat medians ms | Repeat wins |
|---|---|---|---|---|---|
| Kitchen |112128 to 104192|8464 to 7952|6.325 to 6.425|5.968 to 5.952|13/22|
| Bathroom |166144 to 155136|6416 to 5904|4.900 to 4.906|4.483 to 4.521|12/22|

No consistent timing benefit. Leave the policy unchanged. Selected
pipelines retain their previous SPIR-V. Register count stayed at 80,
no SASS or verified spill reduction. Separately, unroll hints on the
lamp and sample loops gave the same Kitchen register count and binary
size as roompanels. Early per-light hemisphere tests showed no clear
additional gain in short comparisons against roomprofile.
