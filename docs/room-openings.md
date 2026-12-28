# Static openings and native shader diagnostics

Same Windows RTX 4070 Ti, driver 621.47, Vulkan Release [room panel setup](room-panels.md).
Build rt_projected_vk and rt_nri_vk_gbuffer_probe. Static full-ray preview, one secondary
bounce, 3840x2160 fixed samples reduced 2x2 to full HD (4 spp equivalent).
No frame reuse. Resident GPU times exclude CPU setup, AS build, readback,
presentation and reduction. No speed claim for a moving camera.

    python experiments/renderer-performance/room_openings.py
    python experiments/renderer-performance/room_history.py kitchen vulkan --openings --train

The new selector looks for four vertical, opaque, exactly joined rectangle
pairs around an emitter. A light sample strictly inside that cavity and
a receiver below it must cross a wall if their segment exits outside the
lower opening. The second case uses two flanking window wall rectangles,
their common height range and the smaller width. Photometric lights, gaps,
unrecognized mesh ordering, margins around the edges and short segments
fall back to standard queries. No scene IDs or room coordinates. Reuses
light buffer lanes, so never mix --room-openings with roompanels.spv or
--room-panels with roomopenings.spv. Only for the matching opaque preview.
The geometry argument is in real arithmetic. Margins are heuristic and
do not certify numerical equivalence for arbitrary geometry or drivers.

[Measurements](measurements/room-openings.json). Two launches per candidate
in ABBA order, each interleaved with the same reference shader that ignores
the auxiliary light fields. Discard two warmups, 18 pairs per launch,
six frames per batch. No clipping. Times are medians of batch means.

|Scene|Reference ms during openings|Panel ms|Openings ms|Openings P95 ms|Openings wins vs reference|
|---|---|---|---|---|---|
|Kitchen|7.224 / 7.284|6.505 / 6.469|6.170 / 6.199|6.333 / 6.349|36/36|
|Bathroom|3.977 / 4.057|4.483 / 4.480|4.495 / 4.567|4.752 / 4.943|0/36|

Kitchen found four lights vs three, CPU scan 23.7–26.2 ms. About 14.7%
less GPU time than roomprofile and 4.7% less than roompanels by averaging
the corresponding medians. Bathroom found none, scan 10.3–11.1 ms.
All compared linear HDR and display pixels matched. Leave opt-in.
A separate Kitchen history run (5.752, 5.990, 5.771, 7.595 ms) did not
pass the two-order gate, so kept panels. Bathroom kept roomtrim.
Sub1 109/110 motivate tracking paired wins, magnitudes, and tail costs
separately. These are descriptive observations, no randomized PAC guarantee.

## Nsight Graphics 2026.4.1 and CUDA 13.2 nvdisasm

    python experiments/renderer-performance/room_ngfx.py kitchen roomprofile
    python experiments/renderer-performance/room_ngfx.py kitchen roomopenings --compact-ids
    python experiments/renderer-performance/room_ngfx.py kitchen dxr

[Static counts](measurements/room-ngfx.json). Separate GPU Trace Profiler
launches in isolated output folders. Some runs produced a diagnostic
ucode.elf even though counter capture failed. This side effect is not
guaranteed. The first Kitchen openings ELF was emitted in the working
directory. A fresh directory with SPIR-V ID renumbering reproduced its
112512-byte executable section byte for byte. Each reported Vulkan ELF
had one main entry. Bathroom roomprofile is diagnostic only, not the
selected roomtrim reference.

|Kitchen shader|Registers|Decoded instructions|LDL|STL|
|---|---|---|---|---|
|roomprofile|72|6890|30|17|
|roompanels|80|6898|0|0|
|roomopenings|80|6922|0|0|

Count decoded instruction lines including NOP, not bytes divided by 16.
There are address gaps and nvdisasm disabled dataflow analysis. Local
loads/stores can also implement addressable arrays. These counts do not
establish runtime spill traffic or prove that fewer spills caused a
speedup. GPU performance counters unavailable on both APIs, independently
confirmed by Nsight Compute ERR_NVGPUCTRPERM. No usable DXR ELF.
