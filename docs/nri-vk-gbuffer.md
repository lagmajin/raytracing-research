# NRI Vulkan offscreen G-buffer probe

`rt_nri_vk_gbuffer_probe` is a standalone Vulkan raster pass meant to validate the first screen-space visibility buffer needed by a hybrid renderer. It loads a `.rt` scene through `rtcore`, creates an offscreen Vulkan render pass, wraps its native Vulkan device with NRI v192, and compares the returned attachment data against `Scene::intersect` at the same pixel centers.

The color attachments are world position (RGBA32F), oriented flat normal (RGBA32F), camera-to-hit distance (R32F), scene material index (R32_UINT), and scene primitive index (R32_UINT). A D32F depth attachment resolves nearest visible surface. Miss IDs are `0xffffffff`; raster-edge pixels use that same ID sentinel and position alpha 2 so a hybrid consumer can tell them from cleared misses (position alpha 0). Interior hit position alpha is 1. Quads are split into two raster triangles but preserve their single scene primitive index.

The framebuffer origin and readback rows are top-left / top-down. The vertex shader projects the scene's `CameraFrame` and flips Vulkan NDC Y so raster pixel `(x,y)` uses the same center `(x+0.5,y+0.5)` as `cameraRay`. Vulkan divides clip coordinates by `w`, so the shader scales NDC x/y by camera depth before writing `gl_Position`; writing normalized x/y directly with camera depth as `w` would shrink geometry by another depth factor. Ray distance is `length(position-eye)`, matching the CPU unit-ray `Hit.t` within float conversion tolerance. Pixel-center edge coverage can differ between ray intersection and Vulkan's top-left fill rule; the shader tags an edge band for exact-ray fallback rather than treating that raster decision as final.

The CPU reference intersects in double precision while vertex positions, clip coordinates, and raster interpolation use 32-bit floats. The default `interpolate` mode preserves the raster-interpolated world position. It allows maximum absolute world-position component and ray-distance errors of `5e-4`. On an RTX 4070 Ti, the 64x64 triangles scene had maxima `2.54404e-4` and `2.73503e-4`; 999 pixels exceeded `3e-5` in position, 746 in distance, and 1003 in either metric. An 80x48 variant had maxima `2.38721e-4` and `2.40187e-4`, with 1722 exceeding `3e-5` in either metric. A low-resolution 8x8 version kept IDs and coverage but had 12 pixels beyond `5e-4` (max position and distance errors `0.00329` and `0.00343`).

`--position-mode ray-plane` recomputes the pixel-center camera ray from `gl_FragCoord` and intersects the selected flat primitive plane. The 64x64 test then had zero pixels beyond `3e-5`, with maximum position and distance errors `9.66e-7` and `1.00e-6`; the 80x48 test also had zero, with maxima `8.22e-7` and `1.01e-6`. The 8x8 downscale had zero beyond `3e-5`, with maxima `5.41e-7` and `5.13e-7`. The selected plane's CPU ray intersection differed from the full CPU hit by at most `4.44e-16` in these scenes. This is a correctness comparison, not a timing result; the mode adds per-fragment ray construction and a plane solve.

The ray-plane mode tags edge pixels with position alpha 2 and plane-solve fallback pixels with alpha 3; both receive miss-sentinel IDs so a hybrid consumer can resolve them with its exact ray path. It falls back when the plane normal is degenerate, the absolute ray/normal dot product is below `0.1`, or the intersection is non-finite or behind the camera. A 64x64 grazing-plane fixture routed 126 pixels to this fallback. A separate 8x8 shared-edge fixture routed 4 pixels to the edge fallback, counted separately from misses. IDs are required to match exactly outside either fallback category. The tested tolerances and threshold cover these small scenes; other world scales and angular configurations need further validation.

## Build and run

The target is opt-in under `RT_ENABLE_NRI_PROBE` and requires NRI v192 plus the Vulkan SDK. If only the Vulkan probes are needed, set `RT_NRI_ENABLE_D3D12=OFF`; this avoids building NRI's optional D3D12 backend. Compile the shaders separately, then pass their SPIR-V files to the probe:

```powershell
cmake -S . -B build-nri-probe -DRT_ENABLE_NRI_PROBE=ON -DRT_NRI_ENABLE_D3D12=OFF
cmake --build build-nri-probe --config Release --target rt_nri_vk_gbuffer_probe
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -S vert shaders/nri_gbuffer.vert -o build-nri-probe/Release/nri_gbuffer.vert.spv
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -S frag shaders/nri_gbuffer.frag -o build-nri-probe/Release/nri_gbuffer.frag.spv
build-nri-probe/Release/rt_nri_vk_gbuffer_probe.exe scenes/triangles.rt build-nri-probe/Release/nri_gbuffer.vert.spv build-nri-probe/Release/nri_gbuffer.frag.spv
build-nri-probe/Release/rt_nri_vk_gbuffer_probe.exe scenes/triangles.rt build-nri-probe/Release/nri_gbuffer.vert.spv build-nri-probe/Release/nri_gbuffer.frag.spv --position-mode ray-plane --dump-tsv build-nri-probe/Release/gbuffer.tsv
```

The source scene subset is triangles and quads with flat normals and a pinhole camera. Spheres, authored vertex normals, aperture, and media are rejected. The probe reports CPU/GPU hit counts, edge and plane fallbacks, ID mismatches, strict `3e-5` exceedance counts, and maximum position/normal/distance errors. `--dump-tsv` writes a versioned, top-down per-pixel record at float `max_digits10` precision. It is an offscreen correctness test, not a beauty renderer or a performance benchmark.
