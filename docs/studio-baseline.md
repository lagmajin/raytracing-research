# Junkshop resident rendering benchmark

Can the same backend reproduce a frame after restarting, and how long does a subsequent render take?

Windows, RTX 4070 Ti, driver 621.47, Release builds, renderer revision 277e30b. The benchmark uses the Blender Benchmark Junkshop scene, not a Cycles timing. Supply the asset separately. Use Python 3.11+ and the [Studio export prerequisites](junkshop-studio.md). The launcher expects rt_dxr.exe and rt_nri_vk_gbuffer_probe.exe in the Release directories under build-hybrid-preview-dxr and build-hybrid-preview-vulkan respectively, with matching shaders.

From the repository root, with the benchmark main.blend path adjusted locally:

~~~powershell
python experiments/renderer-performance/blender_geometry.py main.blend out/fiber.rt --studio --studio-hair --studio-glass-normal
python experiments/renderer-performance/studio_tubes.py out/fiber.rt out/normal.rt --native
python experiments/renderer-performance/studio_baseline.py out/normal.rt out/repeat.json
~~~

Compare the input SHA-256 first. [Recorded JSON](studio-baseline.json) contains every GPU and host request time in milliseconds. The input digest covers the scene file only, not external resources. Use a quiet GPU. Clock rates and other applications were not controlled.

- 1920 × 1080, 12 spp cap, DXR seed 42 and Vulkan default seed, wave queue, native hair, quality texture mode, glass and normal maps enabled. No dial enhancement.
- Four separate resident processes in DXR / Vulkan / Vulkan / DXR order. Save one PFM then warm up with one trace. Time ten further trace requests per process without image readback. Host request time includes waiting for the result. No external OIDN.
- Pool 20 samples per backend. Median averages ranks 10 and 11. Nearest-rank P95 is rank 19. DXR measured 374.19 / 381.20 ms and Vulkan 270.76 / 278.28 ms (median / P95). Two starts cannot establish long-term stability.
- Both saved PFM hashes matched across restarts within each backend. They differed between backends. This checks repeatability on this machine, not physical correctness or equal quality. These are maintainer measurements, not an independent replication.

For a useful replication report, include the renderer commit, driver, GPU, scene digest, raw JSON, and any changes to the build or sampling settings. Avoid uploading scene assets.

[Resident CUDA OIDN and GPU Filmic through PNG completion](studio-png.md)
