# Fixed primary visibility

Opt-in Vulkan, static pinhole only. Build rt_projected_vk and
rt_nri_vk_gbuffer_probe. Measured on Windows, RTX 4070 Ti, driver 621.47,
MSVC 19.51 Release. Compare against roomopenings for Kitchen, roomtrim
for Bathroom in the same binary. Sample positions, light samples, and
path seeds are identical across launches and dispatches. Same single
secondary bounce and 3840x2160 center samples reduced 2x2 to full HD
(4 spp equivalent) as [openings](room-openings.md). These are repeated
evaluations of a fixed sample set, **not** progressive sampling or motion.

    python experiments/renderer-performance/room_fixed.py
    python experiments/renderer-performance/room_fixed.py --mask
    python experiments/renderer-performance/room_history.py kitchen vulkan --fixed --train

SpecId 102 separates the first dispatch from readers. Binding 8 stores
the triangle ID after edge correction, distance and two barycentrics
as four 32-bit words. The third coordinate is reconstructed in the
original subtraction order. A miss is explicit. Allocate 132710400 bytes
(126.56 MiB) once, then read 16 bytes per sample instead of tracing
8294400 camera rays per repeat. No reuse across launches. Scenes, camera,
aperture, material state, time, geometry and sample sequence must stay
fixed. Changes require a fresh pass. No light mix, accumulation or
adaptive buffers may alias the hits.

The mask variant additionally packs primary active area-sample bits into
the high byte when the mesh fits 24 bits (all-ones reserved) and there
are at most four emitters. The preview uses one stochastic sample per
light via RT_MATCHED_CENTER, despite the area loop setting of 2. Clear
bits include geometric rejection and zero weight, so this is not a
general visibility buffer for changing BSDFs. Reevaluate contributions
and trace secondary hits. No color cache.

[Hit only](measurements/room-fixed.json) and [active mask](measurements/room-mask.json).
Each paired run alternates order for 22 batches of six dispatches per
variant. Discard two warmups and unpaired capture. Independent stream
runs use one dispatch per timestamp with 97 retained durations out of
99 plus a final capture. No frame readbacks inside the stream. Retain
outliers following sub1 111, without assuming a variance bound. Separate
single-dispatch statistics launches validate the build path. GPU timing
excludes pipeline compilation, scene and AS setup, resize, copy and display.

|Scene and variant|Paired reference → candidate ms|Median pair saving|Stream median / mean / P95 / max ms|At most 5 ms|
|---|---|---|---|---|
|Kitchen hits|5.655 → 5.064|10.0%|5.190 / 5.857 / 6.283 / 33.534|32/97|
|Kitchen mask|7.350 → 5.354|27.2%|5.650 / 6.501 / 16.046 / 16.607|3/97|
|Bathroom hits|5.192 → 4.132|20.3%|4.257 / 4.304 / 5.151 / 5.240|89/97|
|Bathroom mask|4.360 → 3.089|29.5%|3.267 / 3.291 / 3.733 / 4.016|97/97|

Each candidate won 20/20 against its paired baseline. Different load
between launches precludes a direct comparison between the two candidates.
First stream dispatch with construction took 33.60 / 23.44 ms in Kitchen
and 6.19 / 4.71 ms in Bathroom respectively. Linear HDR hashes matched
for build and reuse. Register counts in the read pipelines were 72 / 80
in Kitchen and 80 / 80 in Bathroom. No dynamic spill counts. A rejected
prototype reused the accumulation push field in single-light rooms and
changed 1691964 Bathroom display pixels. The dedicated specialization
prevents this conflict. Tests of arbitrary overlapping triangles, dynamic
lights and moving viewpoints are outside this fixed-sample experiment.

## Both vertices

    python experiments/renderer-performance/room_fixed.py --bounce
    python experiments/renderer-performance/room_sustain.py

The --fixed policy compares the [two-vertex mask](measurements/room-bounce.json)
with the same uncached reference. Use --train to force an ABBA run. Only
select when both launch orders clear the existing speed gate and hashes
match. The CPU probe uses --fixed-primary with roomstaticbounce.spv.
This path indexes bit 2*i+vertex for each lamp i, for one indirect path
and one sample at each of the primary and first secondary vertices only.
Other counts trace normally. It can omit up to eight shadow queries per
sample, not eight guaranteed savings. All secondary intersection, material,
light and MIS evaluation for active samples still runs. Counters were not
available to measure actual traversal counts. No additional bytes over
the hit-only buffer. This is useful when the sample set remains invariant.
Do not compare its FPS to generating fresh independent samples every frame.

Kitchen paired median 5.871 → 2.106 ms, median ratio 0.357. Bathroom
4.031 → 2.296 ms, ratio 0.566. Both won 20/20. Build, paired and stream
linear HDR hashes matched their references. Kitchen stream showed 68/97
within 5 ms and 8.685 ms P95 despite the median of 2.242 ms. Bathroom
97/97 and 3.297 ms P95. The read shaders report 72 and 80 registers and
100352 and 125440 bytes respectively. No assertion about dynamic spills.
The older single-vertex mask and hit-only measurements above predate
the two-vertex variant. The hit-only trial also used a redundant read
barrier per repeat, now issued only before the first reader.

Build note: a full Vulkan rebuild exposed a missing environmentLight
start parameter in path_wave.glsl. Its non-node variant ignores this
parameter. Verified compilation only for the wavefront path.

## Full runs, including cold dispatches

[Two runs per scene and API](measurements/room-sustain.json), reversing
the order on the second run. Pool all timing samples, no outlier removal.
Report FPS as 1000 divided by the mean of GPU milliseconds. Vulkan counts
255 stream dispatches per run including the build, excluding the separately
timed output capture. DXR uses the previously verified roomstill binary,
128 resident samples per run and its own depth-3 profile. DXR hashes matched
the earlier roomstill output. API workloads are not equivalent. No swapchain,
display, resize, readback, AS or shader build in these FPS figures.
Sub1 112 motivates reporting observed positive excess max(t-5,0) averaged
over all frames. No distribution assumed, no future guarantee.

|API|Room|Mean ms|FPS|P95 ms|Max ms|Within 5 ms|Mean excess ms|After first 32 per run, P95 ms|
|---|---|---:|---:|---:|---:|---:|---:|---:|
|dxr|bathroom|4.453|224.6|5.287|6.107|225/256|0.0356|5.077|
|dxr|kitchen|3.925|254.7|4.686|5.362|253/256|0.0024|4.600|
|vulkan|bathroom|2.315|432.0|2.997|5.437|509/510|0.0009|2.983|
|vulkan|kitchen|2.648|377.7|6.898|29.481|479/510|0.3326|2.825|

[ABBA training](measurements/room-fixed-policy.json) also selected the
two-vertex mask for both rooms. Training subprocesses took 17.40 s for
Bathroom and 29.01 s for Kitchen. At those particular GPU deltas it
would take roughly 9296 and 13741 repeats to recover that cost. The next
launch used each cached policy and matched its hash (warm medians 2.341
and 2.919 ms). Large between-launch differences remain. The history
stores a decision, not the visibility buffer. Rebuild visibility on
startup. This option has no benefit for a one-shot render.

The latest shader measurements are driver executable statistics, not
SASS or runtime spill counts. The earlier opening-only SASS numbers
do not carry over to these variants. Nsight Compute still reported
ERR_NVGPUCTRPERM on the independent counter check.
