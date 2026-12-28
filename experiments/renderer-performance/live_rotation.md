# GPU-resident RELAX with camera rotation

Use tools/build_nrd.ps1 and the external NRD/NRI paths from docs/nrd.md.
Set RT_LIVE_NRD=ON in the DXR and Vulkan build trees. Supply RT_NRD_ROOT,
RT_NRD_LIBRARY and RT_SHADERMAKE_LIBRARY, plus RT_NRI_ROOT, RT_NRI_LIBRARY
and RT_NRI_RUNTIME for DXR. Vulkan uses its own existing NRI build. Tested
with NRD 4.18, NORMAL_ENCODING=2, DXIL and SPIR-V embedded. No SDK binaries
are in git. Build rt_dxr and rt_nri_vk_gbuffer_probe in Release. Off by default.

- --live-nrd uses the existing direct queue and GPU-local textures. Vulkan
  uses the hybrid raster/ray-query path. D3D12 requires width divisible by
  16 and total pixels divisible by 32. No CPU round trip for NRD inputs.
  At 1080p four float4 guide/radiance planes cost 126.56 MiB in the buffer
  and another 126.56 MiB as textures, excluding output and NRD internals.
- --live-nrd-flat uses the visible primary surface even for mirrors.
- --temporal-view uses the independent history filter, now with the previous
  camera basis. Static pinhole scenes only. Console commands rotate,
  rotate-step and rotate-trace take absolute yaw pitch in radians then
  x y z offset. They save, read back or keep the result resident respectively.
  DXR --present 0 supports arrows, WASD, QE, R to reset and Esc to exit.
- RELAX_DIFFUSE processes combined radiance as one signal. No separated
  specular lobe. World motion is zero, with changing current/previous view
  matrices. Two wavelet iterations, no prepass, 16-frame diffuse history.
  For an ideal planar mirror, unfold the first reflected hit behind the
  plane and reflect its normal. This reuses an existing hit without another
  ray. Not exact for curved mirrors, rough lobes, multiple reflections,
  moving objects or refraction. Background misses have no secondary guide.

## Reproduction

Use the same scenes, 64-sample references and build directory names as
[live_temporal.md](live_temporal.md). Run from the repository root.

~~~powershell
foreach($mode in 'history','flat','virtual'){
  python experiments/renderer-performance/live_rotation.py $mode
}
python experiments/renderer-performance/rotation_compare.py
~~~

RTX 4070 Ti, i7-13700KF, 1920×1080, one primary sample, depth four,
Vulkan one indirect and one area sample. 12 warmups then 100 linear steps
from yaw 0.06 pitch -0.02 and offset X 0.04 towards zero. Command RTT
includes renderer completion, excluding startup, presentation and image
readback. Save at zero and after 32 stationary updates. Display RMSE
against the same API's 64-sample reference, Reinhard plus sRGB, 0–255.
Bathroom mirror crop [1170,1880) × [50,490). Not a flicker metric.

| Room / API | History | Primary RELAX | Virtual RELAX | Paused | Mirror primary → virtual |
|---|---:|---:|---:|---:|---|
| Bathroom DXR | 53.053 | 26.005 | 23.220 | 23.293 | 40.701 → 29.992 |
| Bathroom VK | 48.539 | 29.483 | 25.757 | 23.532 | 44.188 → 28.474 |
| Kitchen DXR | 42.673 | 19.212 | 19.217 | 18.618 | — |
| Kitchen VK | 20.740 | 12.379 | 12.367 | 10.046 | — |

Final virtual run (100 frames per row). The non-NRD baseline used the
same motion with an earlier build. The NVIDIA driver reported an unsupported
D3D12 OPTIONS22 capability query in NRI. Rendering and finite output checks passed.

| Room / API | History fps | RELAX fps | Mean GPU ms | Max command RTT ms | RTT >16.67 ms |
|---|---:|---:|---:|---:|---:|
| Bathroom DXR | 152.7 | 103.6 | 9.00 | 11.23 | 0 |
| Kitchen DXR | 158.4 | 114.6 | 7.95 | 10.57 | 0 |
| Bathroom VK | 147.1 | 95.5 | 9.78 | 11.74 | 0 |
| Kitchen VK | 106.0 | 79.5 | 11.93 | 13.68 | 0 |

Separate DXR stationary --live-nrd --present 240 issued 60.20 and 62.22
Present calls/s in Bathroom and Kitchen. Not a monitor refresh measurement.
Earlier primary-only RELAX trial had one 56.6 ms Kitchen DXR wall time.
Startup and long-tail behavior are not bounded by this short test.

## Issue probes in descending order

- #88 texture_residency.py tests unique linear RGB albedo maps only.
  Bathroom 9 maps, FP32/FP16/UNORM8 payload 75994560/37997280/18998640
  bytes, decoded RMSE 0/0.00010344/0.00107970. Kitchen 18 maps,
  80070828/40035414/20017707 bytes, RMSE 0/0.00007857/0.00096189.
  No out-of-range channels here. No GPU compression or runtime claim.
- #87 blas_policy.py compares DXR flags on identical indexed faces.
  GPU AS build / median of 12 resident dispatches in ms, trace, memory,
  build respectively. Bathroom 6.76/5.49, 3.43/4.52, 2.18/4.88.
  Kitchen 21.82/4.69, 20.72/4.40, 23.75/4.41. Memory and build yield
  identical PFMs, but vs trace 6 Bathroom pixels differ (max linear error
  9.319) and 14 Kitchen pixels (max 1.43e-6). No default change.
- #86 above is the static pinhole single-layer baseline. No multi-layer
  reservoir splatting or dynamic geometry yet.
