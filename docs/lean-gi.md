# Motion GI load sharing and a Mitsuba control

Windows Release, RTX 4070 Ti, 1920×1080. Same [moving GI protocol](moving-gi.md), baseline 587b8b0 with motion reuse enabled, separate resident ABBA quality and timing runs. GPU fps = 1000 / mean timestamp ms, 192 translation frames per mode. Wall time excludes presentation. Static and yaw timings and individual runs in [raw data](measurements/lean-gi.json). Desktop load was uncontrolled. No external DRAM counters.

| Room | GPU fps old → new | New p95 ms | New ≤5 ms | New wall fps | Turnaround HDR MSE both |
|---|---:|---:|---:|---:|---:|
| Kitchen DXR |187.4 → 186.8|6.32|33.3%|175.7|0.30787|
| Bathroom DXR |177.1 → 176.3|6.46|1.0%|168.8|4.81312|
| Kitchen Vulkan |126.2 → 128.7|8.56|0%|125.7|0.06448|
| Bathroom Vulkan |192.8 → 177.9|7.49|34.4%|167.9|2.40935|

All 12 PNG pairs match byte for byte. Errors compare to the corresponding 128-sample reference, not to Mitsuba. No stable 200 fps. Keep both optional.

* DXR --lean-gi-view (rt_lean_gi_dxr) shares exact-address guide and color records between active lanes. A successful lookup can avoid two 16-byte logical loads, with extra registers, shuffles and branching. No demonstrated speedup. Rejected alternating two taps, Kitchen MSE 0.31143 and Bathroom 4.8484.
* Vulkan cuts/leanmotion.spv (rt_projected_vk) confirms interior shadow candidates without fetching triangle IDs. The two endpoint predicates cannot be true in this interval. Same queries, less candidate work. Rejected early primary confirmation combined with this change, Kitchen MSE 0.06661. Bathroom slowdown was variable across runs.
* Vulkan cuts/pairedmotion.spv adapts [sub1 temporal coupling](https://github.com/lagmajin/rendering-research-sub1/blob/44ef3d8b8d2f615e00117dff7a9ebd0d5c2c5c32/experiments/sampling/30-temporal-math/note.md). For two primary rectangle points, keep the rotation for two frames and toggle half of the first coordinate on odd frames. Together the pairs cover four quadrants at the same pixel in real arithmetic. Not a correspondence guarantee for moving surfaces. Recheck every shadow. Existing material policy stays separate. [ABBA vs lean](measurements/paired-gi.json) gives Kitchen 127.0 → 127.6 fps, Bathroom 177.5 → 180.2. Turnaround MSE 0.06448 → 0.06405 and 2.40935 → 2.40446. Static 0.02062 → 0.02090 and 0.28084 → 0.28658. Small inconsistent gains, no default adoption.

## Matched control

The live room importer approximates plastic by diffuse, rough conductors by GGX with an alpha floor, dielectric variants by a common glass and reduces texture resolution. Live Vulkan also rasterizes primary hits. Do not use these live rates as a Mitsuba comparison.

Build rt_matched_dxr, rt_dxr, rt_nri_vk_gbuffer_probe and rt_projected_vk. Use Mitsuba 3.10 cuda_ad_rgb and Dr.Jit 1.6.0. The control uses the room OBJ positions and faces, flat normals, RGB diffuse constants (white for mapped inputs), rectangular emitters, camera, box reconstruction, maximum path depth 3 and four centered primary rays per output pixel. DXR uses --matched-center at 3840×2160. Vulkan uses full-ray, one indirect bounce after the primary, with --area-samples 2 to enable stochastic MIS and matched.spv overriding the actual budget to one point per light in both MIS directions. No temporal reuse, denoising or presentation. Mitsuba samples a 2×2 grid manually and uses independent path random numbers. Disabling jitter for the entire stratified sampler introduced structured light sampling artifacts and was rejected.

This isolates a shared material subset. Emission sidedness, light selection, intersection tolerances, random sequences and MIS implementations can still differ. Vulkan loops over lights. Equal camera spp does not imply equal shadow work. The separate original-material Mitsuba image keeps the same short depth and film settings. Four spp is noisy, not ground truth.

[Linear RGB results](measurements/matched-rooms.json). Kitchen mean Mitsuba / DXR / Vulkan = 1.06172 / 1.06194 / 1.03769. Bathroom = 2.75616 / 2.75540 / 2.75916. Vulkan Kitchen has a 2.26% lower mean which needs further investigation. Means do not demonstrate pixel agreement.

Run from the repository root after preparing the rooms and references in moving-gi.md, using PowerShell 7 with UTF-8 redirection.

```powershell
$d = 'experiments/renderer-performance'
python "$d/matched_rooms.py" > out/matched.log
python "$d/motion_gi.py" --lean > out/lgi.log
python "$d/motion_gi.py" --lean --timing > out/ltime.log
python "$d/motion_report.py" --lean
python "$d/motion_gi.py" --paired > out/pgi.log
python "$d/motion_gi.py" --paired --timing > out/ptime.log
python "$d/motion_report.py" --paired
```
