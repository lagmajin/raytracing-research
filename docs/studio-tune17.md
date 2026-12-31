# Resident strand layout tuning and Vulkan load

RTX 4070 Ti, 621.47, Windows MSVC Release. Junkshop normal.rt, 17 sources, 51,328 native strands. Production WFL 1920x1080, depth 4, seed 42, adaptive 12 spp setting, no denoising. One launch records six resident frames, one final PFM. Report median GPU timestamps from frames 2–6 and peak process dedicated WDDM bytes sampled approximately every 10 ms including startup. Short peaks can be missed. Calibration costs multiple scene loads, not included in GPU times.

[All launches](measurements/tune17.csv) and [two-job experiment](measurements/tune17-gate.json). Run from the repository with local assets:

```
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/tune17a resident selected leaf4096 leaf2048 leaf8192 leaf1024 leaf16384 leaf4096 selected
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/tune17b resident selected leaf4096 leaf2048 leaf8192 selected leaf8192 leaf2048 leaf4096 selected --calibrate
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/tune17c resident selected calibrated calibrated selected
python experiments/renderer-performance/bench_fiber_gate.py out/interiors/studio/normal.rt J:/tune17gate
```

A is a screen, B calibrates and C independently loads the result. Selected is always the corrected single BLAS. Leaf is the maximum strands per BLAS. Compare each API with its own linear reference. All 42 single-job films had zero maximum absolute error. All eight paired films also matched one another.

## Low-contention results

Arithmetic means of qualified B and C launch medians, maximum observed memory per row. The low-contention subset is for comparing layout cost. It does not represent expected latency under other workloads.

|API|BLAS|Launches|ms|MiB|
|---|---:|---:|---:|---:|
|DXR|1|3|200.441|1014.09|
|DXR|7|1|189.616|1014.33|
|DXR|13|4|186.547|1014.25|
|DXR|26|1|190.701|1014.25|
|Vulkan|1|5|217.113|1483.26|
|Vulkan|7|2|203.826|1483.39|
|Vulkan|13|4|199.085|1485.77|
|Vulkan|26|2|207.579|1454.02|

Auto retained the existing DXR 4096 fallback. Vulkan saved 4096 after B. In C alone Vulkan was 215.94 vs 199.60 ms. DXR C included one 403.97 ms transitioning baseline, reported in the CSV but not pooled with quiet launches. In A even identical Vulkan 13-BLAS launches took 497.02 and 496.82 ms under competition. Do not attribute that entire difference to partitioning.

## Selection and scheduling

GPU Engine PDH samples are pairs of own utilization and summed other-process utilization on the same busiest engine, roughly 90 ms apart while the process runs, including preparation. They are not exact per-frame hardware occupancy. Require five samples at own usage >=15%, max/min steady frame ratio <=1.30, and either 75% of samples at <=12% external usage or 70% at >=20%. Compare within class only. Require two trials each, nonoverlapping times and at least 3% median improvement, veto any output error or measured class regression above 2%. Fallback on insufficient evidence. The cache uses existing scene, API, adapter, driver, binary and sampling identity. Auto does not retrain on every frame. Calibration uses the existing 17-light Full HD harness. No private assets or cached machine identifiers are committed.

Ray Studio Paths > Hair BLAS Auto or CLI --fiber-blas auto --fiber-shadow auto --gpu-memory auto --scene-memory auto. Manual override --fiber-blas spatial --fiber-leaf 8192. Non-native paths are not tuned.

WDDM contention is a demonstrated contributor, not a reconstruction of the earlier uninstrumented run. In A Vulkan single, external samples fell from around 40% to near zero during a launch ranging from 543 to 232 ms. Separate NVIDIA telemetry in C only saw up to 51.5 C at >90% GPU usage. Clocks varied and were not synchronized to frame boundaries. No thermal or clock causality inferred.

The opt-in Vulkan job scheduling setting serialized (CLI --serialize-gpu) exposes the existing native submission mutex to offline Studio jobs. Both processes must participate. Independent/serialized/serialized/independent pairs had group wall times 9.98/10.39/10.27/11.56 seconds. Independent launch medians ranged 221.87–481.77 ms versus 223.16–225.58 ms serialized. GPU timestamps exclude up to 784 ms queued before submission. Keep manual because wall-time samples overlap. No effect on unrelated external apps is promised.

Source checks: renderer #138, sub1 #22 and ff7dac8d unchanged during tests. Sub1 volume bracket work does not address GPU scheduling. No source checkpoint advanced.
