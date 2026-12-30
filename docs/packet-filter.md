# Collaborative taps, hierarchical penumbra tests and NILE grid

[Raw results](measurements/packet-filter.json) • [baseline](material-order.md)
• [witness ranking](srdh.md) • [earlier CPU screens](temporal-z.md)

## Reproduce

RTX 4070 Ti, Windows driver 621.47. Release DXR Agility 722
(rt_dxr_agility and dxr_cluster_shader), Vulkan interactive triangle queries
(rt_nri_vk_gbuffer_probe, glslangValidator Vulkan 1.2). Use the same local
fixtures as the baseline. Commands from repository root:

```
python experiments/renderer-performance/packet_checks.py
python experiments/renderer-performance/material_order.py --packets
python experiments/renderer-performance/material_order.py --packets --vk --hot-cuts
python experiments/renderer-performance/temporal_z.py --nile
```

Kitchen 1920×1080, dynamic and tiled 512². DXR moves half a 128² sphere grid,
Vulkan alternates prebuilt masks for two quad poses. Tiled adds background
geometry. Neither dynamic fixture exercises mapped Kitchen albedo. They
control for shader and traversal costs. Compare each API to its own base.

DXR CLAS depth 4, 2 spp, seed 42, 16 resident frames with AS updates.
Vulkan full-ray MIS depth 4, two indirect paths, two area draws (VK16 uses
16 primary area draws), 18 resident traces. Discard two initial timings.
Three process runs per configuration, forward/reverse/forward. Report
medians of GPU medians, P95s, mean wall times and observed peak DXGI local
or EXT_memory_budget local usage. Timestamps exclude loading, pipeline
creation and saves. Heap counters include allocator variation. No new
per-pixel buffers. Saved linear RGB vs ordinary path, maximum changed pixel
count and RMSE over runs (DXR last frame, Vulkan both poses summed for
count and worst RMSE, one Kitchen view). Shadow count is the first DXR
run's reported hardware shadow queries. Not an all-frame equality claim.

## Implemented variants

* **collab** adapts [Collaborative Texture Filtering](https://research.nvidia.com/labs/rtr/publication/akeninemoller2025collaborative/).
  Two active peers sharing a 2×2 footprint each read one row and exchange
  with the peer before applying their own weights. Different footprints and
  inactive peers retain the old path. Vulkan compares four atlas indices.
  DXR compares layer and cell at mip zero and uses hardware filtering for
  other LODs. Shader interpolation can differ from fixed-function weights.
  This is pair sharing, not full wave deduplication. CPU check on 512 aligned
  Kitchen tabletop footprints gave 4.00, 3.03, 2.51 and 2.25 logical loads
  per pixel at 1×, 2×, 4×, 8×. This does not model cache traffic.
* **recent** and **srdh** use the previous hit or the four-vote heuristic.
  **penumbra** and **ranked** respectively add a restricted
  [Hierarchical Penumbra Casting](https://users.aalto.fi/~ailat1/publications/laine2005eurographics_paper.pdf)
  experiment. For one opaque candidate, check all four corners of the light,
  then the requested 2×2 quadrant, then its 4×4 child. A covered convex cell
  implies coverage of the sample in exact arithmetic under fixed origin and
  consistent orientation. The same nonzero signed plane numerator fixes
  determinant sign across all four corners. The FP32 guard is not a proof.
  Ambiguous cells fall back to the existing point test and hardware.
  This tests one branch per sample, not a full scene shadow hierarchy.
  **combined** adds paired filtering to ranked. DXR flags use --clas-
  followed by these mode names.
* **hot** uses the existing Vulkan projected quadrant mask with the SRDH
  candidate. Accumulate covered quadrants for the same receiver and lamp
  only if the offset side is stable. Recheck when the candidate changes and
  more than eight samples remain. Stop when all four quadrants are covered.
  Restricted to opaque triangle fixtures. No transfer of history across poses.

## Measurements

API|Scene|Mode|GPU ms|P95 ms|Wall ms|MiB|Changed|RMSE|Shadow rays
---|---|---|---:|---:|---:|---:|---:|---:|---:
|DXR|dynamic|base|1.5078|2.3207|1.9433|90.09|0|0|936722|
|DXR|dynamic|collab|1.6271|2.3882|1.9082|90.09|0|0|936722|
|DXR|dynamic|recent|1.4444|2.0984|1.8135|90.09|0|0|936722|
|DXR|dynamic|penumbra|1.6660|2.2058|1.8815|90.15|0|0|936722|
|DXR|dynamic|srdh|1.5483|2.1818|1.8555|90.09|0|0|936722|
|DXR|dynamic|ranked|1.5299|2.0127|1.7881|90.15|0|0|936722|
|DXR|dynamic|combined|1.4915|1.9559|1.7465|90.15|0|0|936722|
|DXR|tiled|base|1.5201|2.2433|1.8380|90.69|0|0|926590|
|DXR|tiled|collab|1.5273|2.0358|1.7932|90.69|0|0|926590|
|DXR|tiled|recent|1.3988|2.0867|1.6697|90.69|0|0|926431|
|DXR|tiled|penumbra|1.5012|2.2209|1.7708|90.75|0|0|926431|
|DXR|tiled|srdh|1.4848|2.2595|1.7575|90.69|0|0|926437|
|DXR|tiled|ranked|1.4833|2.1895|1.7630|90.75|0|0|926437|
|DXR|tiled|combined|1.5002|2.0702|1.7686|90.75|0|0|926437|
|DXR|kitchen|base|18.1657|19.6622|18.1563|658.44|0|0|5261949|
|DXR|kitchen|collab|19.0356|21.2838|19.9742|658.44|3606|9.9951e-07|5261949|
|DXR|kitchen|recent|19.7934|22.0722|20.5052|658.44|0|0|5154312|
|DXR|kitchen|penumbra|20.8328|23.0182|21.7679|658.44|0|0|5154312|
|DXR|kitchen|srdh|19.7923|20.9067|20.0439|658.44|0|0|5170098|
|DXR|kitchen|ranked|20.4359|21.7185|20.2616|658.44|0|0|5170098|
|DXR|kitchen|combined|20.6664|22.0258|20.8259|658.44|3606|9.9951e-07|5170098|
|VK|dynamic|base|0.3539|0.3577|0.4393|117.67|0|0|-|
|VK|dynamic|collab|0.4134|0.6860|0.5721|103.61|0|0|-|
|VK|dynamic|recent|0.3835|0.3913|0.4800|117.67|0|0|-|
|VK|dynamic|penumbra|0.4410|0.4917|0.5445|117.67|0|0|-|
|VK|dynamic|srdh|0.3838|0.3863|0.4572|117.67|0|0|-|
|VK|dynamic|ranked|0.4420|0.5237|0.5523|117.67|0|0|-|
|VK|dynamic|combined|0.5036|0.7418|0.6438|103.61|0|0|-|
|VK|tiled|base|0.3758|0.3828|0.5004|125.29|0|0|-|
|VK|tiled|collab|0.4241|0.6675|0.5726|111.23|0|0|-|
|VK|tiled|recent|0.4108|0.5093|0.5200|125.29|0|0|-|
|VK|tiled|penumbra|0.4787|0.8006|0.6213|125.29|0|0|-|
|VK|tiled|srdh|0.4066|0.4755|0.5205|125.29|0|0|-|
|VK|tiled|ranked|0.4675|0.7685|0.6057|125.29|0|0|-|
|VK|tiled|combined|0.5180|0.8048|0.6606|111.23|0|0|-|
|VK|kitchen|base|15.2962|28.3876|19.6140|1142.36|0|0|-|
|VK|kitchen|collab|15.9775|25.7808|19.8119|1126.92|0|0|-|
|VK|kitchen|recent|14.3289|25.1504|17.3968|1136.73|0|0|-|
|VK|kitchen|penumbra|17.1986|17.9710|17.1552|1136.73|0|0|-|
|VK|kitchen|srdh|14.3547|25.5107|16.8834|1136.73|0|0|-|
|VK|kitchen|ranked|17.7606|18.7883|17.4891|1136.73|0|0|-|
|VK|kitchen|combined|19.7478|20.9628|20.1629|1122.67|0|0|-|
|VK16|dynamic|base|0.5950|0.9381|0.7822|117.67|0|0|-|
|VK16|dynamic|srdh|0.6683|0.9705|0.8437|117.67|0|0|-|
|VK16|dynamic|hot|0.7021|0.9987|0.8651|117.67|0|0|-|
|VK16|tiled|base|0.6241|0.8858|0.8020|125.29|0|0|-|
|VK16|tiled|srdh|0.7009|0.9739|0.8361|125.29|0|0|-|
|VK16|tiled|hot|0.7369|1.1205|0.9139|125.29|0|0|-|
|VK16|kitchen|base|19.5644|29.5386|21.1856|1142.36|0|0|-|
|VK16|kitchen|srdh|18.6085|25.7666|19.9030|1136.73|0|0|-|
|VK16|kitchen|hot|19.4345|21.4413|20.3260|1136.73|0|0|-|

## Confirmation

Vulkan Kitchen on one resident AS. Each slot has 24 trace timings (ms GPU,
wall), alternating forward and reverse. For two draws slots are base, recent,
srdh. For sixteen they are base, srdh, hot. Require identical saved frames,
>3% GPU median savings, <10% P95 growth and <3% wall regression. Validate
with 12 pairs and require >3% GPU savings again. If base is the finalist the
second pass measures base twice. Only select within the measured run.

* packets: 13.7572 / 13.4316 / 13.2582 ms. Validation base vs srdh 13.3754 / 13.1597 ms. Selected base.
* hot-cuts: 20.1834 / 18.6633 / 19.4679 ms. Validation base vs srdh 20.4534 / 18.7456 ms. Selected srdh.
* DXR dynamic, four additional alternating pairs, base vs recent 1.5101 / 1.4484 ms.
* DXR tiled, four additional alternating pairs, base vs recent 1.5276 / 1.4723 ms.

The DXR hierarchy did not reduce shadow queries further than checking the
same blocker at the sampled point. This is expected for one endpoint per
invocation: a covered parent implies a covered point. The extra cell tests
can only pay off if reused. Dynamic DXR saved no queries and tiled saved
at most 159 with the previous-hit policy. Differences in these short runs
are not evidence of reduced traversal. Keep previous global defaults.
For the two DXR grid fixtures only, the benchmark applies recent when both
rounds have zero changed pixels, at least 3% median reduction, at most 10%
P95 and 3% wall regression, and at most 5 MiB extra. Both passed and
the selected replays took 1.4356 and 1.4648 ms with zero changed pixels.
Vulkan Kitchen validated SRDH at 16 primary light draws only. All decisions
are local to this benchmark. Sub1 f227e6d1 and the latest issues were unchanged.
DXR paired taps differed in 3606 Kitchen pixels. Vulkan matched the
saved baseline. No evidence that adding pair shuffles to native sampling
is profitable for these scenes. Heap differences are not a proven saving.

The CPU check also generates 65536 random configurations. Cumulative guarded
FP32 accepts for the whole light, half-width and quarter-width cells were
22110, 30875 and 35794. All accepted sample points agreed with a separate
FP64 linear solve. This is a numerical check, not a universal guarantee.

## NILE pilot

[NILE](https://research.nvidia.com/labs/rtr/publication/ahmed2026nile/)
section 4.2, jittered grid element only. Interleave reversed scalar digits
with Bayer diagonal and random grid translation per pixel and emitter.
Not a full high-dimensional NILE path sampler. CPU checks for aligned
power-of-four blocks through 4096 points and diagonal pairs. Use the
[temporal Z protocol](temporal-z.md) at 1080p with 16 accumulated frames
and a separate 64-frame reference. The static Kitchen Vulkan timings are
24 traces in a single session per mode. No inference of reliable speedup
under large P95 variation. Mode 0 is independent, 3 is the grid.

Draws|Mode|GPU ms|P95 ms|MSE at 16|Block MSE
---|---|---|---|---|---
|1|0|7.8491|46.0321|0.25314724|0.01583661|
|1|3|7.4956|40.6597|0.25447629|0.01590355|
|2|0|15.4127|46.5753|0.07406792|0.00463918|
|2|3|13.0690|14.3775|0.07422871|0.00464761|
|4|0|28.1950|49.4666|0.02870435|0.00179714|
|4|3|24.4161|60.9208|0.02951244|0.00185192|

The grid increased 16-frame pixel MSE at every tested count. Remains opt-in.
