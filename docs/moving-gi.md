# Moving diffuse history

RTX 4070 Ti, Windows Release, 1920×1080, resident renderers. Compare the previous split GI variant (3121bf6) with the opt-in motion variant. The camera moves through a static scene. Direct lighting is updated every frame. Eligible diffuse hits can hold indirect light for one update in alternating 8×8 tiles after six GI samples. Require displacement <8 px, normal cosine >0.99 and depth difference ≤max(0.0002,0.003z) after reprojection. The ninth count bit follows the nearest history sample to prevent consecutive holds. No extra history plane. The four-neighbor display filter now operates around the previous projection during movement. Its isolated GI highlight limit never feeds back into history.

This is biased. Depth and normals cannot prove material or visibility agreement. Thin edges, real highlights and disocclusions remain risks. Reset history on lighting or geometry changes. The hold test is stricter than ordinary temporal accumulation.

## Horizontal motion

| Scene/API | GPU fps old → new | New GPU p95 ms | New ≤5 ms | New wall fps | Linear RGB MSE at turnaround old → new |
|---|---:|---:|---:|---:|---:|
| Kitchen DXR |201.1 → 195.8|5.705|45.3%|182.2|0.32120 → 0.30787|
| Bathroom DXR |185.2 → 175.5|6.485|2.1%|166.3|4.95864 → 4.81312|
| Kitchen Vulkan |102.7 → 122.1|9.052|0%|118.4|0.07452 → 0.06448|
| Bathroom Vulkan |144.1 → 185.3|6.172|20.3%|176.7|2.63974 → 2.40935|

Vulkan improves on both rooms. DXR loses throughput even with an exploratory explicit filter unroll, which was discarded. No stable 200 fps. Kitchen DXR worst 100 pixel squared error sum remains about 131887. Static Bathroom Vulkan MSE increases from 0.28069 to 0.28084. Keep defaults unchanged.

## Reproduce

Build rt_dxr, rt_live_gi_dxr and rt_motion_gi_dxr in build-hybrid-preview-dxr. Select --gi-view or --motion-gi-view. Build rt_nri_vk_gbuffer_probe and rt_projected_vk in build-hybrid-preview-vulkan. Select cuts/livegi.spv or cuts/motiongi.spv with --temporal-view. Use the existing out/interiors scene layout and run from repository root in PowerShell with NumPy, Pillow and glslangValidator available.

```powershell
$d = 'experiments/renderer-performance'
python "$d/transport_reference.py"
python "$d/motion_reference.py"
python "$d/motion_gi.py" vulkan dxr > out/mgi.log
python "$d/motion_gi.py" --timing > out/mtime.log
python "$d/motion_report.py"
```

DXR 1 spp, Vulkan raster primary with two area samples and one indirect sample, MIS, depth 4. Separate per-API 128-sample references (Vulkan two 64-sample means). Compare within each API. Quality captures after 32 stationary traces, at x+0.024 and upon return in 0.002 steps. Fixed seeds, no independent variance estimate. Timing uses separate ABBA runs, 32 warmups then 32 stationary, 96 translation and 32 yaw frames per run. FPS is reciprocal mean duration across both runs, excluding startup, image readback and presentation. Desktop load is uncontrolled. Yaw measured for timing only. [Raw times and errors](measurements/moving-gi.json). Local gallery in out/transport/motion/compare.html.
