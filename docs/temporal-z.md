# Temporal area-light sampling and paper screening

[Queue](transport-backlog.md) · [GPU measurements](measurements/temporal-z.json)

## Kitchen on Vulkan

RTX 4070 Ti, Windows, driver 621.47. Release rt_nri_vk_gbuffer_probe,
glslangValidator Vulkan 1.2, full-ray MIS, static 1920×1080, depth 4.
Run `python experiments/renderer-performance/temporal_z.py` after building
the probe. The new --sequence-frames advances the frame key on every interactive
view or trace without enabling history. All shader changes are opt-in.

[Ahmed et al.](https://research.nvidia.com/labs/rtr/publication/ahmed2026zpp/)
§ Temporal Z Sampling, eq. 5 inspired the interlaced mode. This is a restricted
4×4 Morton tile experiment on primary rectangular light coordinates. XOR the
low frame bits into the pixel code and digitally shift a 2D Sobol starting point.
Retain the existing within-frame point offsets. Refresh the tile seed every
16 frames. PerPixel (1) and interlaced (2) visit the same offsets in different
orders over a full cycle. No full-path Z shuffle, nonuniform or 3D extension.
The existing CPU Z sampler does not do this temporal exchange.

Count means primary draws per emitter and indirect paths, not camera rays.
For one draw, RT_Z_ONE overrides the primary budget for both MIS directions
while the host keeps the area path enabled. Independent conventional reference
uses frames 48–111 with four draws, averaged on CPU. It is noisy and static,
not ground truth. Compare mean linear RGB after 4 and 16 frames to reference.
Block MSE averages each nonoverlapping 4×4 RGB residual before squaring.
Separate GPU timestamps for 24 resident traces after two warmups, no readback
in timing. Each variant ran once, so small timing differences are inconclusive.

Count|mode|GPU median ms|P95 ms|4 frame MSE|16 frame MSE|16 frame block MSE
---|---|---:|---:|---:|---:|---:
|1|base|7.8861|48.0560|3.1415669|0.2531472|0.01583661|
|1|PerPixel|7.9964|47.7121|3.1359154|0.2505995|0.01635410|
|1|TZ|7.5887|34.5664|3.1362563|0.2505995|0.01635410|
|2|base|13.7702|27.5090|0.8224708|0.0740679|0.00463918|
|2|PerPixel|13.8736|55.3319|0.8202326|0.0731132|0.00480696|
|2|TZ|13.3278|38.2262|0.8211508|0.0731132|0.00480696|
|4|base|27.3217|29.6632|0.2671343|0.0287044|0.00179714|
|4|PerPixel|26.2731|29.1299|0.2660561|0.0283182|0.00187424|
|4|TZ|25.7498|30.4133|0.2662833|0.0283182|0.00187424|

Do not adopt globally. Shorter windows can differ despite identical sets
at the cycle boundary. Lower pixel error can hide spatially correlated error.
Camera motion, independent seeds, DXR and accumulation after denoising remain open.

## CPU screens

Run `experiments/renderer-performance/kitchen_screen.py` with numpy, trimesh
and embreex. These measure available reuse, not GPU speed. The probes adapt
ideas from the linked queue rather than reproducing the complete algorithms.

* Collaborative filtering: Kitchen TabletopBSDF, 512 random phases, aligned
  8×4 footprints, repeat addressing. Four taps/pixel become 1.406, 0.595,
  0.324 and 0.211 unique texels/pixel at 1×, 2×, 4× and 8× magnification.
  Identical reconstruction with the same arithmetic. At 1× no group fits 32
  unique fetches. Wave communication, actual UV distributions and decoder
  cost remain unmeasured.
* Penumbra projection: 80×45 Kitchen pinhole, opaque OBJ subset, lamp295.
  Project one center occluder onto the rectangle. For each light cell, require
  all four corners strictly inside the same projected triangle and between
  receiver and light. This convex test assumes one determinant sign for all
  corners. The guarded homogeneous constraints enforce that through T, whose
  numerator is independent of the corner. All skipped centers were checked by
  Embree. For 2², 4², 8², skipped 2144/13512, 12415/54048 and 58229/216192.
  At 8² add 3378 pilot rays and 184518 corner tests. Single-level grid only.
  No full hierarchy, transparent materials or floating-point proof.

Run `experiments/renderer-performance/estimator_screen.py` for synthetic
discrete moments. It enumerates all outcomes, not runtime.

* Noise: eight weighted value-noise octaves on 65536 positions. Keep the
  lowest four and sample one remaining octave by amplitude. Five evaluations
  instead of eight (37.5% fewer) with RMS 0.03447. Unbiased for this sum,
  but mean bias +0.001188 after squaring. Do not silently apply to roughness.
* Product sampling: 4096-point 1D light distribution followed by a 32-bin
  warp fitted to the BSDF. At lobe center 0.4 relative variance fell from
  1.075 to 0.00474. With only x<0.28 visible it rose from 3.066 to 59.23.
  Visibility and proposal support must be tested before GPU integration.

Sub1 f227e6d1 and recent issue lists were unchanged during this experiment.
