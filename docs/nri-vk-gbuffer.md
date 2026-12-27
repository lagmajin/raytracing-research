# NRI Vulkan offscreen G-buffer probe

`rt_nri_vk_gbuffer_probe` is a standalone Vulkan raster pass meant to validate the first screen-space visibility buffer needed by a hybrid renderer. It loads a `.rt` scene through `rtcore`, creates an offscreen Vulkan render pass, wraps its native Vulkan device with NRI v192, and compares the returned attachment data against `Scene::intersect` at the same pixel centers.

The color attachments are world position (RGBA32F), oriented flat normal (RGBA32F), camera-to-hit distance (R32F), scene material index (R32_UINT), and scene primitive index (R32_UINT). A D32F depth attachment resolves nearest visible surface. Miss IDs are `0xffffffff`; raster-edge pixels use that same ID sentinel and position alpha 2 so a hybrid consumer can tell them from cleared misses (position alpha 0). Interior hit position alpha is 1. Quads are split into two raster triangles but preserve their single scene primitive index.

The framebuffer origin and readback rows are top-left / top-down. The vertex shader projects the scene's `CameraFrame` and flips Vulkan NDC Y so raster pixel `(x,y)` uses the same center `(x+0.5,y+0.5)` as `cameraRay`. Vulkan divides clip coordinates by `w`, so the shader scales NDC x/y by camera depth before writing `gl_Position`; writing normalized x/y directly with camera depth as `w` would shrink geometry by another depth factor. Ray distance is `length(position-eye)`, matching the CPU unit-ray `Hit.t` within float conversion tolerance. Pixel-center edge coverage can differ between ray intersection and Vulkan's top-left fill rule; the shader tags an edge band for exact-ray fallback rather than treating that raster decision as final.

The CPU reference intersects in double precision while vertex positions, clip coordinates, and raster interpolation use 32-bit floats. The probe allows a maximum absolute world-position component error and ray-distance error of `5e-4`. On an RTX 4070 Ti, the 64x64 triangles scene (camera depth about 1.7–5.6, geometry coordinates within about 2 units of the origin) had maxima `2.54404e-4` and `2.73503e-4`; a non-square 80x48 variant had maxima `2.38721e-4` and `2.40187e-4`. At the stricter `3e-5` threshold, 1003 pixels exceeded it in the 64x64 scene. The CPU pixel-center ray's independent intersection with its selected primitive plane differed from `Hit.p` by at most `4.44e-16`, isolating the observed discrepancy to float raster interpolation. These measurements calibrate this probe's small test scenes; larger coordinate scales and grazing intersections need their own tolerance study. A low-resolution 8x8 version of the triangles scene preserved IDs and coverage but exceeded the `5e-4` value tolerance on 12 pixels (max position and distance errors about `0.00329` and `0.00343`), so the current numeric acceptance range does not cover coarse low-resolution sampling. IDs are still required to match exactly outside the edge fallback band. A separate 8x8 scene with a shared diagonal placed through pixel centers produced 4 edge fallbacks, which are counted separately from misses.

## Build and run

The target is opt-in under `RT_ENABLE_NRI_PROBE` and requires NRI v192 plus the Vulkan SDK. If only the Vulkan probes are needed, set `RT_NRI_ENABLE_D3D12=OFF`; this avoids building NRI's optional D3D12 backend. Compile the shaders separately, then pass their SPIR-V files to the probe:

```powershell
cmake -S . -B build-nri-probe -DRT_ENABLE_NRI_PROBE=ON -DRT_NRI_ENABLE_D3D12=OFF
cmake --build build-nri-probe --config Release --target rt_nri_vk_gbuffer_probe
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -S vert shaders/nri_gbuffer.vert -o build-nri-probe/Release/nri_gbuffer.vert.spv
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -S frag shaders/nri_gbuffer.frag -o build-nri-probe/Release/nri_gbuffer.frag.spv
build-nri-probe/Release/rt_nri_vk_gbuffer_probe.exe scenes/triangles.rt build-nri-probe/Release/nri_gbuffer.vert.spv build-nri-probe/Release/nri_gbuffer.frag.spv
```

The source scene subset is triangles and quads with flat normals and a pinhole camera. Spheres, authored vertex normals, aperture, and media are rejected. The probe reports CPU/GPU hit counts, edge fallbacks, ID mismatches, value mismatches, and maximum position/normal/distance errors. It is an offscreen correctness test, not a beauty renderer or a performance benchmark.
