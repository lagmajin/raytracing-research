# Shadow candidate ranking and a fitted glass curve

[Raw trials](measurements/srdh.json) • [Fixture and build setup](material-order.md)
• [CPU pilots](cross-order.md). Windows, RTX 4070 Ti 621.47, Agility preview 722,
Release. Run `python experiments/renderer-performance/material_order.py --srdh`
and again with `--glass`. Use `--dxr` or `--vk` to isolate a backend.

Kitchen 1080p, dynamic and tiled 512². DXR CLAS 2 spp, depth 4, 16 resident frames
including AS updates, first two excluded from GPU statistics. Vulkan full-ray
MIS, two area samples, two indirect samples, depth 4, 18 timed traces excluding
the first two. DXR moves spheres. Vulkan switches two prebuilt quad poses,
so do not compare backend speeds directly. Tiled adds background geometry.
Three processes per cell in forward/reverse/forward order. Compare to base
within each suite. Median of per-run GPU medians, P95s, wall means and local
memory readings (DXGI or EXT_memory_budget, not allocation deltas).
Maximum changed pixels and RMSE across saved linear PFM checks (DXR last
frame, Vulkan one Kitchen view or summed counts and worst RMSE for two poses).
No startup, shader compilation or image saves in GPU time.

Suite|API|Scene|Mode|GPU ms|P95 ms|Wall ms|MiB|Changed|RMSE
---|---|---|---|---:|---:|---:|---:|---:|---:
|srdh|dxr|dynamic|base|1.5196|2.1352|1.8451|90.0859|0|0|
|srdh|dxr|dynamic|recent|1.4607|1.8384|1.6740|90.0859|0|0|
|srdh|dxr|dynamic|srdh|1.5125|2.0180|1.7531|90.0859|0|0|
|srdh|dxr|tiled|base|1.5273|1.9495|1.7978|90.6875|0|0|
|srdh|dxr|tiled|recent|1.4920|1.9637|1.7057|90.6875|0|0|
|srdh|dxr|tiled|srdh|1.4879|1.9109|1.6930|90.6875|0|0|
|srdh|dxr|kitchen|base|16.8418|18.5556|17.4965|658.4414|0|0|
|srdh|dxr|kitchen|recent|18.6665|19.9928|19.0158|658.4414|0|0|
|srdh|dxr|kitchen|srdh|19.0924|20.2070|19.2506|658.4414|0|0|
|srdh|vk|dynamic|base|0.3536|0.3590|0.4604|117.6680|0|0|
|srdh|vk|dynamic|recent|0.3840|0.3945|0.5016|117.6680|0|0|
|srdh|vk|dynamic|srdh|0.3840|0.3872|0.4811|117.6680|0|0|
|srdh|vk|tiled|base|0.3747|0.3811|0.4812|125.2930|0|0|
|srdh|vk|tiled|recent|0.4103|0.5936|0.5467|125.2930|0|0|
|srdh|vk|tiled|srdh|0.4077|0.4717|0.5409|125.2930|0|0|
|srdh|vk|kitchen|base|14.7840|26.0924|17.9439|1142.3555|0|0|
|srdh|vk|kitchen|recent|17.5958|30.6558|19.0423|1136.7305|0|0|
|srdh|vk|kitchen|srdh|13.8763|26.1487|16.6722|1136.7305|0|0|
|glass-fit|dxr|dynamic|base|1.4976|1.8076|1.6643|90.0859|0|0|
|glass-fit|dxr|dynamic|glass|1.5114|1.8777|1.6472|90.0859|0|0|
|glass-fit|dxr|tiled|base|1.5160|1.8543|1.7273|90.6875|0|0|
|glass-fit|dxr|tiled|glass|1.4781|1.8177|1.6510|90.6875|0|0|
|glass-fit|dxr|kitchen|base|16.1894|17.3577|16.3722|658.4414|0|0|
|glass-fit|dxr|kitchen|glass|16.2079|17.0696|16.7054|658.4414|0|0|
|glass-fit|vk|dynamic|base|0.3529|0.3567|0.4521|117.6680|0|0|
|glass-fit|vk|dynamic|glass|0.3534|0.3560|0.4548|117.6680|0|0|
|glass-fit|vk|tiled|base|0.3752|0.3775|0.4575|125.2930|0|0|
|glass-fit|vk|tiled|glass|0.3757|0.3832|0.4700|125.2930|0|0|
|glass-fit|vk|kitchen|base|14.1180|15.9437|14.4320|1142.3555|0|0|
|glass-fit|vk|kitchen|glass|14.1394|28.4192|16.6609|1142.3555|12681|7.50835e-06|

## Shadow candidates

[SRDH](https://diglib.eg.org/items/9db26612-687a-4854-80f9-71d2bf349012)
motivates the priority heuristic. No driver BVH edits. Learn from committed
opaque shadow hits within a single invocation. Recent retains the last face.
SRDH mode uses a saturating four-vote majority counter, reinforced by confirmed
retests. No cross-frame history. The division-free projected triangle test
rejects endpoints, near edges, grazing and short segments. Only the first
triangle of a DXR quad is tested. A miss or uncertain case always falls through
to hardware. Moving procedural spheres never seed the DXR candidate. This is
a guarded FP32 test, not an interval proof. Use original opaque FP32 geometry
only. No new buffers. DXR --clas-recent / --clas-srdh, Vulkan RT_SRDH=1 / 2.

Kitchen DXR reported 5,261,949 / 5,154,312 / 5,170,098 shadow queries
(base/recent/votes). Extra loads and branching are possible costs, not
profiled causes. Dynamic reported 936,722 in all modes, so its apparent
speedup cannot be attributed to skipped queries. Tiled saved at most 159.
One dynamic recent run had a 7.69 ms median. Keep DXR defaults.

Vulkan Kitchen, 24 alternating trials per mode per session on a single AS,
then 12 base/finalist pairs. Admission requires equal saved images, >3% GPU
median savings, P95 below 110% and wall below 103%, then >3% GPU savings
and wall at most 103% on validation. JSON slots base/recent/votes, [GPU, wall] ms.
First session 13.6214 / 13.1907 / 13.5664, recent passed 13.7123 → 13.1056.
Repeat 13.1284 / 12.7731 / 12.4356, votes failed 12.8312 → 12.5264.
Apply only the measured session winner in the benchmark. No universal
preference or VRAM reduction inferred. Vulkan skipped-ray counts not measured.

## Glass

[Belcour, Bati and Barla](https://belcour.github.io/blog/slides/2020-brdf-fresnel-decompo/index.html)
inspired a constrained four-function fit. This independent specialization uses
constant and Schlick terms plus two SVD residual modes from 80 IORs in [1.3,1.7].
Fold weights for air to IOR 1.5 into 257 FP32 entries. Other ratios, exit
and total internal reflection stay analytic. Regenerate with
`python experiments/renderer-performance/fresnel150.py`. On 65,537 cosine
samples, CPU double interpolation of rounded entries gives RMSE 3.5902e-5,
peak 1.0736e-4 vs exact unpolarized Fresnel. Schlick RMSE 0.01628.
GPU baseline already uses the analytic expression. Small probability changes
can redirect entire paths. The two synthetic grids have no glass and serve as
negative controls only. Keep --clas-glass-fit / RT_FRESNEL150 experimental.

Sub1 f227e6d1 (tensor contraction ordering) did not supply a shadow or glass method.
