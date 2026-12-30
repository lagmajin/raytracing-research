# Cross-wave packet scheduling

[Raw measurements](measurements/cross-order.json) and [baseline setup](material-order.md).
Windows RTX 4070 Ti 621.47, Release, Agility preview 722. Use the same builds and fixtures,
then run `python experiments/renderer-performance/material_order.py --cross`.
DXR --clas-cross / --clas-predict and Vulkan RT_CROSS_TILE=1 / 2 are experiments.

Each 8x8 compute group (two 32-lane waves here) samples 16 packet centers.
Rank by primary material class, roughness bucket and material ID (cross), or
replace ID with the cell of a unit-length reflected endpoint (predict).
A stable tie break on source index assigns each packet exactly one output slot.
The two waves then render their assigned 2x2 packets, including secondary rays,
using original coordinates. This groups paths before shading, not at every bounce.
It adds 0.25 primary probes/pixel, two barriers and 128 bytes of group memory.
No full-frame scratch or reuse of guide hits. Partial edge groups permute before bounds checks.

Kitchen 1080p, dynamic and tiled 512². DXR 2 spp depth 4 moving spheres,
Vulkan 2 area and 2 indirect samples depth 4 alternating prebuilt quad masks.
Different scenes and integrators across APIs. Three independent runs per cell,
median of per-run GPU median, P95, mean wall time and local usage readings.
GPU includes ordering and DXR updates. All compared linear PFM pixels matched
(DXR last frame, Vulkan both poses or one static view). No full sequence claim.

API|scene|mode|GPU ms|P95 ms|wall ms|MiB
---|---|---|---:|---:|---:|---:
|dxr|dynamic|base|1.8299|2.3659|1.9341|90.0859|
|dxr|dynamic|cross|1.7341|2.1164|1.9300|90.0859|
|dxr|dynamic|predict|1.9359|2.4382|2.0602|90.0859|
|dxr|tiled|base|1.7285|2.1759|1.9169|90.6875|
|dxr|tiled|cross|1.7377|2.4355|1.9850|90.6875|
|dxr|tiled|predict|1.8304|2.3354|2.0338|90.6875|
|dxr|kitchen|base|19.1831|21.6322|19.5365|658.4414|
|dxr|kitchen|cross|19.5277|20.4570|19.5059|658.4414|
|dxr|kitchen|predict|18.7090|19.9068|18.8283|658.4414|
|vk|dynamic|base|0.3535|0.3560|0.4447|117.6680|
|vk|dynamic|cross|0.3663|0.3682|0.4614|117.6680|
|vk|dynamic|predict|0.3681|0.3707|0.4584|117.6680|
|vk|tiled|base|0.3748|0.3787|0.4811|125.2930|
|vk|tiled|cross|0.3864|0.3897|0.4861|125.2930|
|vk|tiled|predict|0.3875|0.3904|0.4773|125.2930|
|vk|kitchen|base|15.7232|30.7219|19.2127|1142.3555|
|vk|kitchen|cross|14.0307|28.4805|18.2208|1142.3555|
|vk|kitchen|predict|14.1798|15.3550|14.3386|1142.3555|

DXR dynamic looked faster initially but six more alternating process pairs gave
1.5700 base vs 1.6568 cross. Kitchen predict saved 2.47%, below the 3% gate.
Vulkan Kitchen showed high jitter. Within one session, 24 interleaved trials
per mode gave 15.6668 / 15.5107 / 15.1198 ms (base/cross/predict).
Twelve additional base/predict pairs reversed the ranking (13.7824 / 13.8841).
No new default. The prior direction policy remains available.

## Paper feasibility tests

See [ray references](minor-ray-papers.md) and [material references](minor-material-papers.md).
These are adaptations, not reproductions. Only the first ran on both GPUs.
For the rest run `python experiments/renderer-performance/order_pilots.py`
with numpy, trimesh and embreex. CPU geometry subset: opaque non-emitting Kitchen OBJ
meshes, 160x90 camera, no glass or quad occluders.

1. Predicted destination ordering above uses a quantized endpoint rather than
   simplified-scene intersections and a space-filling curve.
2. Hierarchy cut proxy: eight scene octants intersected by unit reflection segments.
   Within tiles, adjacent identical codes rose 91.39% to 98.20%, but identical
   reflected objects (including misses) only 70.85% to 72.02%. Weak proxy.
3. SRDH-inspired first-blocker ranking: train on even columns, test odd, lamp
   center chosen by row. Four mesh candidates in file vs frequency order cost
   27078 vs 19686 candidate queries and left 6768 vs 3474 full queries out of 6771.
   Rechecked positive decisions against full visibility. Compared to zero candidates,
   3297 avoided queries cost 19686 mesh tests. No speed claim or hardware BVH edits.
4. Turquin F=1 view normalization: GGX white furnace directional energy at cosines
   .25/.95 was .8970/.9802 for alpha .125 and .7256/.6853 for .5.
   Dividing by directional energy normalizes that integral by construction but
   swaps the forward/reverse factor ratio away from unity (1.093 and .944).
5. Belcour-inspired angular decomposition: independent four-vector SVD on 192
   synthetic conductor curves, three held-out curves. Angular RMSE .05457 Schlick
   vs .001065 projection. Not the paper's basis. Kitchen lacks measured eta/k,
   so no material replacement. Neither material pilot measures GPU speed.

Sub1 0f946689 and latest issue lists unchanged at completion.
