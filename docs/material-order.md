# Secondary ray order on resident scenes

Windows, RTX 4070 Ti, 621.47, Release, Agility preview 722. [Measurements](measurements/material-order.json).
Build rt_dxr_agility and rt_nri_vk_gbuffer_probe, prepare the fixtures with
`python experiments/renderer-performance/dxr_mixed.py 1 --combo`, then run
`python experiments/renderer-performance/material_order.py` (optional --vk or --dxr).

Material mode compares active half-wave partners once by reflection class (diffuse,
GGX, mirror or transmission), eight roughness buckets, low 24 material bits and X sign.
It exchanges intersection inputs and restores hits to their owners before shading.
Key collisions only affect order. This keeps RNG ownership and avoids a global queue
but cannot change the set of rays in a wave. DXR --clas-material includes the same
primary strip swizzle as --clas-order (direction uses X sign). Vulkan RT_MATERIAL_ORDER
compares against RT_ROOM_WAVE's Y hemisphere grouping. These are local permutations.

## Separate processes

Three runs per cell in forward, reverse, forward order. Median of run medians, P95s,
wall means and observed local memory readings. Last column is maximum number of
changed pixels in saved linear PFM outputs relative to base, within backend.
GPU timestamps exclude startup and output. Memory is DXGI process local usage or
Vulkan EXT_memory_budget local heap usage, subject to driver variation.

API|scene|order|GPU ms|P95 ms|wall ms/frame|MiB|changed
---|---|---|---:|---:|---:|---:|---:
|dxr|dynamic|base|1.5058|1.9355|1.6973|90.0859|0|
|dxr|dynamic|direction|1.5181|1.9261|1.6887|90.0859|0|
|dxr|dynamic|material|1.5478|1.9606|1.7320|90.0859|0|
|dxr|tiled|base|1.5370|1.9611|1.7754|90.6875|0|
|dxr|tiled|direction|1.5365|2.0046|1.7508|90.6875|0|
|dxr|tiled|material|1.5780|2.0411|1.8103|90.6875|0|
|dxr|kitchen|base|16.5063|17.6937|16.7871|658.4414|0|
|dxr|kitchen|direction|17.3389|18.4839|17.2390|658.4414|0|
|dxr|kitchen|material|16.8806|18.1255|18.0813|658.4414|0|
|vk|dynamic|base|0.3536|0.3580|0.4702|117.6680|0|
|vk|dynamic|direction|0.4053|0.4083|0.5263|117.6680|0|
|vk|dynamic|material|0.3861|0.3912|0.4738|119.1055|0|
|vk|tiled|base|0.3747|0.3800|0.4592|125.2930|0|
|vk|tiled|direction|0.4242|0.6965|0.5533|125.2930|0|
|vk|tiled|material|0.4061|0.4928|0.5265|126.7305|0|
|vk|kitchen|base|15.1737|16.1622|15.0517|1142.3555|0|
|vk|kitchen|direction|12.7736|14.2471|12.9853|1136.7305|0|
|vk|kitchen|material|13.1180|15.9169|13.1647|1136.7305|0|

Kitchen 1920×1080, dynamic and tiled 512². DXR CLAS 2 spp, depth 4,
16 frames including updates, first two excluded from GPU statistics, final frame checked.
Vulkan full-ray MIS, two area and two indirect samples, four indirect bounces,
18 traces excluding first two for timing, separate checks of both poses or one Kitchen view.
DXR moves half a 128² sphere grid by 1/256. Vulkan alternates instance masks
over two prebuilt poses of the moving half using quads instead of spheres.
Tiled adds a subdivided backdrop. Vulkan includes both poses in memory and
does not measure AS updates. Compare modes within each backend only.

## Vulkan Kitchen within one session

24 interleaved repetitions per mode alternating forward/reverse, same slot order
in JSON (base, direction, material), pairs in ms (GPU, wall).
Pilot GPU medians 13.4881 / 12.4346 / 12.1439. Separate pilot processes
had even reversed the result (13.9657 base vs 17.6406 material).
Final GPU medians 13.7167 / 12.4787 / 12.6418, wall 13.9114 / 12.6160 / 12.7657,
combined local usage 1142.36 MiB. All three saved outputs matched.
The harness requires >3% GPU savings, P95 below 110% and wall below 103% of base.
Direction won and passed 12 additional base/winner pairs (13.2994 → 12.2956 ms GPU,
13.4292 → 12.4104 ms wall). The selected frame matched base.
Use the selection only in the tested session. Keep defaults elsewhere, including
both dynamic scenes and DXR. No evidence here for universal savings or for
a lower memory requirement. No exhaustive per-frame equality check.

Sub1 update 0f946689 (GMRES) does not address this ordering problem.
