# Live temporal preview and external RELAX experiment

Windows Release, RTX 4070 Ti, i7-13700KF, 1920×1080. From the repository root,
with converted room files in out/interiors/{bathroom,kitchen} and DXR, Vulkan
and NRD probes built (RT_NRD_RELEASE_SDK=ON for the release Agility runtime):

~~~powershell
foreach($api in 'dxr','vulkan'){
  python experiments/renderer-performance/live_temporal.py $api build-hybrid-preview-$api --reference
  python experiments/renderer-performance/live_temporal.py $api build-hybrid-preview-$api --gpu-only
  python experiments/renderer-performance/relax_live.py $api build-hybrid-preview-$api out/live-nrd/Release/rt_nrd_probe.exe
}
python experiments/renderer-performance/live_compare.py
~~~

--temporal-view enables GPU history for textured pinhole previews. DXR also
accepts --present 0 for continuous updates. Console view, step and trace
advance one frame each. No accumulation while blocked on stdin. World-space
translation only, fixed lens and scene. Each ping-pong side stores a float4
mean/count, float4 normal/view depth and one eye position (126.56 MiB total).
Reproject nearest pixel, reject out of bounds, normal dot <= 0.90 or depth
error above max(0.0005,1.5%). Cap previous weight at 7 in motion and 255 at
rest. Subpixel drift, specular ghosts and rejected history can remain.

One primary sample, depth 4, seed 42 initially. Vulkan hybrid uses raster
visibility, one area sample and one indirect sample. Different estimators,
so compare within each API. Four warmups then 100 x translations from
0.04 to 0.0004. FPS includes command round trip and GPU completion, excludes
startup, presentation and saving. P95 is sorted wall_ms[95] in milliseconds.
Late counts renderer wall time above 16.67 ms, excluding Python overhead.

| Room / API | trace FPS / P95 / late | step with readback FPS / P95 / late |
|---|---|---|
| Bathroom DXR | 162.8 / 7.04 / 0 | 133.2 / 8.33 / 0 |
| Kitchen DXR | 166.1 / 9.86 / 0 | 118.4 / 11.82 / 0 |
| Bathroom Vulkan | 125.4 / 14.11 / 0 | 110.5 / 16.21 / 1 |
| Kitchen Vulkan | 107.3 / 10.17 / 0 | 76.9 / 19.93 / 11 |

Separate stationary DXR --temporal-view --present 240 runs issued 153.4
and 114.6 Present calls/s respectively. This does not measure monitor refresh.

Display RGB RMSE (0–255, Reinhard then sRGB) against DXR 64 spp seed 1901
or Vulkan GPU mean of 64 frames (possible shared noise). Same endpoint,
32 additional stationary updates. A finite reference is noisy. No Mitsuba
or CPU parity claim. This measures total image error, not temporal flicker.

| Room / API | raw | moving | paused | separate RELAX input / output frame 4 |
|---|---:|---:|---:|---:|
| Bathroom DXR |99.20|42.75|36.64|99.29 / 34.10|
| Kitchen DXR |90.25|40.01|32.33|90.25 / 21.34|
| Bathroom Vulkan |93.51|37.93|30.28|93.52 / 38.93|
| Kitchen Vulkan |50.52|18.11|12.41|50.54 / 15.51|

--nrd-input exports raw RGB, world normals and depth. External NRI D3D12
NRD 4.18 RELAX_DIFFUSE_SPECULAR consumes both APIs' files, including offset
metadata for camera motion. Sequence x = .003,.002,.001,0 then four repeats.
Combined radiance as diffuse proxy, no true specular separation or secondary
hit distance. Visible blur, especially in mirrors. All outputs finite.
This is offline validation, not native Vulkan NRD or included in live FPS.

## Issue probes, separate from preview defaults

- #90 sparse_walk.cpp, MSVC /O2 /EHsc /std:c++17. 128 cubed grid, 8 cubed
  blocks, both X directions. Shell density tests 4,194,304 to 820,224 with
  identical optical depth and transmittance. 102,528 occupied visits form
  17,408 runs. Alternating slabs yield 262,144 visits and as many runs.
  Still scans the block mask. No hardware query or timing claim.
- #89 visibility_residual.cpp, same flags. A shifted proxy for a thin shadow
  leaks 64 and overdarkens 64 of 1024 points at shift 8 despite zero global
  bias. Enumerating Bernoulli residual correction gives zero conditional
  bias but MSE 0.875 at verification probability 1/8 vs 0.125 at 1/2.
  Negative samples possible. No neural training or acceleration claimed.
- #83 dxr_shards.py EXE scenes/transport_light_mix.rt out/split.pfm --spp 3
  --devices 0 0 --weights 1 2 --serial. Two identical merged PFM hashes on
  one GPU. Distinct batch seeds 42/43, not equivalent to one seed with 3 spp.
  Multiple physical adapters untested.
- #82 MSVC Release baseline vs CMAKE_INTERPROCEDURAL_OPTIMIZATION_RELEASE=ON,
  rt_render 1 spp seed 42 depth 4 --workers 16 --tile 16 --single8 --bvh-lean
  --resident 4. Resident medians Bathroom 524.28 to 499.11 ms, Kitchen
  513.62 to 459.15 ms. Identical PFM hashes per room. Short sequential trial
  using existing baseline build. No PGO, training, or default flag changes.
