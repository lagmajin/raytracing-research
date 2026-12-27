# CPU hybrid primary visibility prototype

## Question

Can a conservative software raster pass produce the first visible surface for a useful subset of the CPU scene, while leaving shadow visibility to the existing BVH? This is a prototype of the primary-visibility split, not a replacement for `rt_render`'s path tracer.

## Prototype

`tools/rt_hybrid_primary.cpp` compares two render paths over the same loaded `Scene` and pixel-center camera samples:

1. Full-ray reference: one `Scene::intersect` primary ray per pixel, followed by fixed midpoint samples on each area light and BVH shadow rays.
2. Hybrid: rasterize opaque triangles and quads into a depth-tested primary buffer, then use the same direct-light and BVH-shadow routine. Misses, projected edges, depth ties, and unsupported scenes use the full primary-ray path.

Both paths use the same simple one-bounce diffuse direct-light calculation. It is intentionally duplicated only as a comparison harness; it does not call the private production `trace()` implementation and does not model its random light selection, MIS, or indirect bounces.

The raster pass projects vertices with the scene camera, splits each quad into two triangles, and reconstructs the world hit with perspective-correct screen barycentrics. Pixels within a small tolerance of a projected edge are marked ambiguous and sent through BVH. A primitive crossing the near plane forces the whole image to ray fallback because this prototype does not clip polygons.

The raster path is enabled only for scenes with diffuse, light, or unlit materials, and with no aperture, medium, opacity map, normal map, smooth vertex normals, or albedo map. Triangles and quads are rasterized. A sphere's projected bounding cube marks a conservative screen rectangle for BVH fallback; this can over-cover, but cannot omit a sphere hit while the sphere stays wholly beyond the near plane. A sphere crossing the near plane forces full-image fallback. Other unsupported geometry or materials also force full-image fallback. Empty raster pixels use a primary ray, so this version does not yet optimize misses.

## Check

Built the dedicated target with MSVC x64 (Visual Studio 18 Insiders, MSVC 19.52), C++17, and the Windows 10 SDK 10.0.26100. The temporary CMake project linked the source against `rtcore`; it did not include D3D12 or DXR libraries. The compiler emitted existing alignment and texture-loader warnings from `rtcore`; the new source compiled without diagnostics.

Run from the repository root:

```powershell
rt_hybrid_primary.exe scenes/triangles.rt
rt_hybrid_primary.exe scenes/cornell.rt
```

On `scenes/triangles.rt` (64×64, pixel-center samples), the all-BVH reference issued 4096 primary rays and 2252 shadow rays. The hybrid issued 1844 primary fallback rays and the same 2252 shadow rays, so 2252 primary rays (55.0%) were replaced by raster visibility. Compared output RMSE was `1.78e-16`; maximum RGB absolute error was `2.45e-15`. These are floating-point differences in the custom one-bounce harness, not a production path-tracer image comparison.

On `scenes/cornell.rt`, sphere rectangles marked 979 unique pixels for BVH fallback. The hybrid used 1065 primary fallback rays, replacing 3031 of 4096 primary rays (74.0%). It kept all 3149 shadow rays and matched the all-ray harness with RMSE `7.66e-17` and maximum RGB absolute error `6.39e-16`. The remaining fallback pixels include misses and projected triangle edges. The small nonzero difference comes from reconstructing raster hits in floating point.

A temporary scene with a sphere crossing the camera near plane selected full-image BVH fallback, as intended. Sphere bounds are a conservative fallback mask, not sphere rasterization or a measured speedup by themselves.

## CPU timing and loss boundary

The executable warms the full-ray path and both hybrid variants, then measures 21 paired renders. Full-ray, preflight hybrid, and legacy hybrid order rotates between pairs. Hybrid timing includes all work after the Scene/BVH build: rasterization, sphere-mask construction, fallback intersections, direct shading, shadow rays, and output allocation. Scene loading and BVH construction are outside the timed regions. Results below summarize three process runs; each process reports the median of its 21 pairs. The Release configuration was used.

| Scene | Primary rays: full → hybrid fallback | Median full → hybrid (ms) | Median paired hybrid/full | Hybrid faster pairs |
| --- | ---: | ---: | ---: | ---: |
| `scenes/triangles.rt` | 4096 → 1844 | 1.201 → 0.808 | 0.695 | 21/21 in each process |
| `scenes/cornell.rt` | 4096 → 1065 | 1.742 → 1.135 | 0.654 | 21/21 in each process |

To estimate a loss boundary, copies of `scenes/triangles.rt` were given one additional red sphere at `(0.35, 0.8, 2.5)`. The sphere size changes which pixels need exact primary fallback; its bounds are deliberately conservative.

| Added sphere radius | Hybrid primary fallback pixels | Hybrid/full median paired ratio | Interpretation |
| ---: | ---: | ---: | --- |
| 0.40 | 3249/4096 (79.3%) | 0.956 | Measured gain remains |
| 0.42 | 3370/4096 (82.3%) | 0.991 | Near parity |
| 0.45 | 3541/4096 (86.5%) | 1.024 | Small regression |
| 0.54 | 4067/4096 (99.3%) | 1.112 | Raster setup is mostly wasted |

In this synthetic scene, the measured crossover is between 82.3% and 86.5% primary fallback. A near-plane-crossing sphere scene uses all 4096 BVH primary rays. Timings are small and the exact boundary depends on geometry, BVH cost, visibility distribution, and machine; it is not a universal threshold. The ordinary triangle and Cornell scenes are well below it and showed a repeatable reduction in total harness time.

## Preflight rejection

The original raster pass could discover a near-plane-crossing primitive after rasterizing earlier geometry. It would then discard that buffer and use BVH for every pixel. The preflight version first checks projected vertex depths and sphere depth intervals for the whole scene; if any primitive needs clipping, it rejects rasterization before allocating or filling the buffer. Both variants produce the same pixels; `legacy_max_abs_error` confirms parity in the executable.

| Scene | Preflight / legacy hybrid median paired time | Result |
| --- | ---: | --- |
| `scenes/triangles.rt` | 0.994 | Within about 1% in the three-process median |
| `scenes/cornell.rt` | 1.000 | No measurable general-scene change |
| Triangles plus a near-plane-crossing sphere appended last | 0.934 | Preflight avoids partial raster work; 6.6% lower hybrid time |

The mixed fallback scene still used all 4096 primary BVH rays. The legacy path was 1.071× the full-ray time; preflight was 1.010×. On this representative rejection case, the extra geometry scan costs less than rasterizing and discarding the partial buffer. The normal scenes show no consistent penalty at this resolution. Keep the preflight check for conservative fallback; the evidence supports avoiding wasted setup, not a general rendering speedup by the preflight scan itself.

## Limits and next step

This prototype's timing is for its shared one-bounce direct-light harness, not `rt_render`'s production path tracer. It reports CPU harness time, primary/shadow ray counts, and pixel error; it does not measure GPU performance. Rasterization scans each primitive's projected bounds, so scenes with few saved primary rays can lose even when output remains exact.

The output excludes stochastic camera jitter, depth of field, textured or normal-mapped shading, transparent visibility, indirect transport, and production MIS. Exact edge handling is deliberately delegated to BVH.

## CPU/GPU primary reference

The CPU tool can write an all-BVH per-pixel reference:

```powershell
rt_hybrid_primary.exe scenes/triangles.rt --dump-reference cpu-primary.tsv
```

`RT_PRIMARY_REFERENCE 1` records width/height, pixel center `(0.5, 0.5)`, top-down rows, and unit-camera-ray distance. Each row contains zero-based `x y`, the `Scene::primitives` index, ray distance (`Hit::t`), and a CPU raster-edge ambiguity flag. Misses use `UINT32_MAX` and distance zero. A quad keeps one scene primitive ID for both of its raster triangles. The header and render summary separately count edge-ambiguous and shared-edge-ambiguous pixels.

`--dump-gbuffer-reference` writes `RT_GBUFFER_REFERENCE 3` for CPU/GPU attribute comparisons. Each stable hit row includes zero-based scene primitive and material IDs, world position, unit-camera-ray distance, normalized geometric normal (`cross(u,v)`), the CPU interpolated `Hit.n` before normal-map application, and raw primitive UV before material transform. Miss, projected edge, and plane-fallback IDs use `UINT32_MAX`; the edge and plane-fallback flags distinguish those rows from clear misses, and their other values are zero. Both triangles of a quad keep the same scene ID. Use the shared smooth-attribute and blocker fixture with:

```powershell
rt_hybrid_primary.exe tests/data/hybrid_attribute_triangle.rt --dump-gbuffer-reference $env:TEMP\cpu-gbuffer-v3.tsv
python tests/cpu_direct_attributes.py build/rt_hybrid_primary.exe
```

The v3 fixture has a textured OBJ triangle with three authored normals and asymmetric UVs, an overlapping blocker, and an area light. The CPU output contains 4096 pixel rows; 601 stable pixels hit the imported triangle. The test checks that the triangle rows carry distinct interpolated normals and UVs and that miss rows use the agreed sentinels.

`--dump-direct-attributes` uses the same CPU `Hit` values to write a linear PFM and one visibility row per tested light. It applies material UV scale/offset and the renderer's repeat, bilinear albedo lookup at LOD 0 to diffuse and unlit receivers. PFM texture samples are already linear; this path does not apply sRGB conversion. The shading cosine uses the authored/interpolated normal aligned to the geometric hemisphere, while the shadow origin moves by signed `1e-7` along the geometric normal and the offset-origin segment ends at recomputed distance minus `2e-7`. Each area emitter uses one fixed `(0.5, 0.5)` sample. The result is a deterministic direct-only Lambertian diagnostic, without MIS or indirect transport.

On the two-light attribute fixture, the check wrote 1328 per-light shadow rows. Removing the albedo texture changed the linear image by up to `1.37379`; replacing the three smooth normals with the geometric face normal changed it by up to `0.103679`. Both changes reached the direct result. The new mode exactly matched the existing flat `nri_two_area_lights.rt` PFM and visibility rows, and the original `--dump-direct` endpoint test still passed. Media, environment, opacity maps, normal maps, non-diffuse/non-unlit materials, and depth-of-field cameras are explicitly rejected by this diagnostic.

The Vulkan comparison contract is the same pixel center, top-down row order, scene primitive ID, `UINT32_MAX` miss, and ray distance `length(worldPosition-eye)`. The latter equals CPU `Hit::t` for a normalized camera ray, subject to the GPU float tolerance. GPU edge sentinels are classified separately from misses. The CPU reference generator and format compile and emit the expected 4096 records for `scenes/triangles.rt`.

The CPU verifier accepts the Vulkan G-buffer TSV and derives a CPU candidate from its primitive ID by intersecting just that primitive with the matching pixel-center camera ray. Edge and plane-fallback sentinels use the full CPU BVH. It compares candidate coverage and IDs with the full-BVH reference and separately measures GPU position/distance error. This input is only a measured GPU output; production use must not trust an external ID buffer without validating its origin and dimensions.

```powershell
$exe = "$env:TEMP\rt-hybrid-primary-build\source\Release\rt_hybrid_primary.exe"
& $exe scenes/triangles.rt --dump-reference "$env:TEMP\cpu-primary.tsv"
& $exe scenes/triangles.rt --verify-gpu "$env:TEMP\rt-nri-gbuffer-rayplane-64-v2.tsv"
& $exe scenes/triangles.rt --dump-direct "$env:TEMP\cpu-direct.pfm" "$env:TEMP\cpu-shadow.tsv"
```

For the Vulkan v2 G-buffer generated at the same 64×64 pixel centers, both the interpolated-position and ray-plane-position TSVs had 2252 hits, 2252 usable IDs, 0 CPU coverage/ID mismatches, and 0 CPU reintersection errors. The TSV SHA-256 values were `ADDD19F8836C74BC1F9EF842156756E2FD45B704CCB5CFC5E64419936DFF69A1` (interpolated) and `552F9FAC926674898E1DDB25428954699A9453EAD53D1981B0E8215001ED4CE3` (ray-plane). Metrics below use componentwise L∞ position error and absolute ray-distance error against CPU `Hit::p`/`Hit::t`; threshold is strictly greater than `3e-5`.

| Vulkan position method | Maximum position error | Maximum distance error | Position over threshold | Distance over threshold | Either over threshold |
| --- | ---: | ---: | ---: | ---: | ---: |
| Interpolated attributes | 2.54406e-4 | 2.73503e-4 | 999 | 746 | 1003 |
| Ray-plane reconstruction | 9.65881e-7 | 9.99092e-7 | 0 | 0 | 0 |

The CPU verifier's candidate path uses the GPU ID to choose one primitive, then recomputes its exact CPU intersection. That costs one primitive test for each usable GPU hit, plus a full BVH test for each explicit edge/plane fallback or failed primitive intersection. In three Release process runs with 21 order-swapped CPU pairs each (GPU render/readback and TSV I/O excluded), median candidate/full CPU times were about 0.365 for interpolated positions and 0.341 for ray-plane positions. These are CPU candidate-processing ratios, not end-to-end GPU hybrid speedups.

The direct-reference export keeps the existing harness lighting model: one center camera sample, one `(0.5, 0.5)` area-light sample per eligible diffuse-surface/emitter pair, the same CPU BVH shadow ray, `point + normal*1e-7` origin offset, `tMin=1e-7`, and `tMax=distance-2e-7`. Its PFM is linear RGB float32, scale `-1.0`, little-endian, and bottom-up in the file, matching `src/rt.cpp::writePfm` and `tools/pfm.py`; the shadow-visibility TSV is top-down. The 64×64 triangle scene emitted 2252 visibility rows. An asymmetric 16×16 scene was read back with `tools/pfm.py::read_pfm`; geometry remained in the expected top rows, confirming the orientation.

Still unverified: Vulkan/GPU parity on the shared-edge and different-ID occlusion cases, plus direct-shadow PFM/mask parity. GPU/CPU offset sensitivity is part of those comparisons; matching IDs alone does not establish matching visibility or color.

### Shadow segment endpoint check

The `--dump-direct` probe now accepts `--shadow-segment original|offset-origin`. The default `original` mode preserves the reference ray: it offsets the receiver by `n*1e-7` but keeps the receiver-to-light direction and distance for the shadow ray. `offset-origin` instead recomputes the segment from the offset point to the sampled light point, normalizes that segment, and uses `tMin=1e-7`, `tMax=segmentDistance-2e-7`. Both variants keep direct-light cosine and radiance based on the original receiver-to-light vector, so this isolates visibility-ray endpoint construction.

On the 64×64, 64-layer fixture, the original mode falsely blocked two corner samples because the sampled light (primitive 65) intersected at `t=3.6167340248769939`, only about `9.30e-10` before the old `tMax=3.6167340258066734`. Recomputing the segment from the offset origin made both pixels visible. A second fixture moves a distinct blocker just in front of the emitter; both modes still report primitive 64 at the center (`t=1.98161767812` and `1.98161769737` respectively). This checks that the fix does not suppress an unrelated primitive near the endpoint.

The production integrator in `src/rt.cpp::Scene::direct` already recomputes `segment=lightPoint-origin` and its distance, but its current constants differ: `tMin=1e-6` and endpoint margin `2e-5`. The probe contract above is intentionally `1e-7` / `2e-7` to match the shared CPU/GPU experiment; its mask is not the production mask. Reproduce the probe and near-blocker check with:

```powershell
python tests/cpu_primary_shadow_segment.py build/rt_hybrid_primary.exe path/to/triangles-64x64.rt
```

## Normal `rt_render` center-ray experiment

The shared candidate builder now serves both this harness and normal `rt_render`. The explicit research options are:

```powershell
rt_render.exe scenes/triangles.rt center-reference.pfm 1 41 4 --camera-center
rt_render.exe scenes/triangles.rt center-raster.pfm 1 41 4 --camera-center-raster
```

Both options require one sample per pixel and a pinhole camera. They use pixel centers and reject combination with another camera sampler, camera pairing, digit shift, adaptive sample budget, or pilot mode. `--camera-center` is the all-BVH reference. `--camera-center-raster` builds candidates from the scene in process, intersects each selected triangle/quad once with that same camera ray, and sends edge/depth ambiguities and failed candidate intersections through the BVH. Clear raster misses are accepted only after the whole scene passed the supported-scene preflight. No external ID TSV is used. The first-hit API is explicit (`traceWithPrimaryHit`); secondary path rays still run through the usual trace intersection path. With the option off, `trace` uses a compile-time specialization that does not test a first-hit pointer in its bounce loop.

The candidate builder supports triangles, quads, and spheres (the sphere's conservative screen rectangle is BVH fallback), with diffuse, GGX, light, or unlit materials. It accepts per-material albedo maps and scene normal maps, and falls back for unsupported geometry/materials, aperture, media, opacity maps, global albedo maps, and linked light/shadow transport. A polygon or sphere crossing the camera near plane rejects rasterization before buffer work. Region rendering was checked in both full-canvas and crop output modes.

For 64×64, 1-spp center-camera renders with seed 41 and max depth 4, the shared image comparison through `tools/pfm.py::read_pfm` was bit-identical for both `scenes/triangles.rt` and `scenes/cornell.rt`. The timed raster path includes candidate generation; scene loading and BVH build are outside `render_ms`. Twenty-one order-swapped pairs were measured, with each mode launched in its own process.

| Scene | BVH primitive tests: reference → raster path plus candidate tests | Raster BVH fallback pixels | Median paired render-time ratio | Raster wins |
| --- | ---: | ---: | ---: | ---: |
| `scenes/triangles.rt` | 22,782 → 11,776 + 2,252 = 14,028 (38.4% fewer) | 0 | 0.828 | 21/21 |
| `scenes/cornell.rt` | 164,749 → 140,501 + 3,031 = 143,532 (12.9% fewer) | 1,065 | 0.977 | 13/21 |

These are CPU timings for a deterministic center sample, not the usual jittered render. The Cornell time reduction was small despite fewer primitive tests; the saved-test percentage is not a speedup prediction.

Candidate preparation is included in `render_ms`; it builds a full-frame buffer even for a narrow region. The candidate vector and temporary sorted-edge vector are reported separately in metadata as `cpu_primary_buffer_bytes` and `cpu_primary_peak_scratch_bytes`. A generated 100,352-triangle terrain scene shows the size tradeoff (1 spp, center camera, depth 1, seed 41):

| Scene and region | Candidate preparation | Candidate buffer + edge scratch | Median raster/reference `render_ms` ratio | Median whole-process ratio |
| --- | ---: | ---: | ---: | ---: |
| 64×64 full frame | about 145 ms | 0.25 MiB + 13.8 MiB | 10.24 (raster slower in 5/5 pairs) | 1.063 (raster slower in 5/5 pairs) |
| 256×256 full frame | about 150 ms | 4 MiB + 13.8 MiB | 0.895 (raster faster in 5/5 pairs) | 0.987 (raster faster in 4/5 pairs) |
| 256×256 canvas, 16×16 region, full-frame preparation before ROI pruning | 143–185 ms | 4 MiB + 13.8 MiB | 143–186 ms raster versus 0.59–0.79 ms reference | raster slower in 3/3 pairs |

The full-frame 64×64 run saves primary traversal but spends far more on building the candidate buffer than the reference spends rendering. At 256×256 the BVH primary workload is large enough to nearly amortize preparation in render time, while whole-process time is near parity because scene loading and BVH construction dominate both runs. A narrow region does not shrink the full-frame raster option's G-buffer preparation and is a clear loss case. Scene size or candidate-test reductions alone do not justify enabling the mode.

When `--camera-center-raster` is combined with the existing `--region`, it traverses the CPU BVH with conservative projected node bounds to find leaves that can touch that region. It then allocates only a region-sized candidate buffer and rasterizes only projected bounds overlapping the ROI. Near-plane-crossing node bounds stay candidates; projected edges still fall back to BVH. Shared-edge counting is skipped in this path because every projected edge pixel already falls back. `--camera-center-raster` without a region keeps the full-frame candidate build, and the default renderer behavior is unchanged.

```powershell
python -c "import sys,tempfile;from pathlib import Path;sys.path.insert(0,'tools');from core_scenes import geometry;p=Path(tempfile.gettempdir())/'cpu-primary-large'/'large-256.rt';p.parent.mkdir(parents=True,exist_ok=True);p.write_text(geometry('large',256),encoding='utf-8')"
$scene = Join-Path $env:TEMP 'cpu-primary-large\large-256.rt'
rt_render.exe $scene roi-reference.pfm 1 41 1 --camera-center --region 120 120 16 16
rt_render.exe $scene roi-raster.pfm 1 41 1 --camera-center-raster --region 120 120 16 16
```

On the generated 100,352-triangle 256×256 terrain (`depth=1`, seed 41), BVH traversal visited 61 nodes and selected 8 scene primitives for the 16×16 ROI. The raster path used 16,384 bytes for the candidate pixels and 112 bytes for traversal/selection scratch; the full-frame option used 4,194,304 bytes plus 14,452,416 bytes for its edge list. Five order-swapped process pairs had median ROI-raster/reference `render_ms` ratio `0.415` (5/5 faster) and median whole-process ratio `0.975` (4/5 faster). The whole-process timer includes process startup, scene loading/build, candidate setup, render, and file output; the render timer includes candidate setup and final draw. Both PFM comparisons were exact.

The research tool also verifies candidate IDs against fresh all-BVH center-ray hits:

```powershell
rt_hybrid_primary.exe $scene --verify-cpu-region 120 120 16 16
```

For the large terrain, nine center, adjacent, and corner regions were checked from both the authored front view and an oblique camera. Every ROI had 256 reference hits, 0 coverage or primitive-ID mismatches, and 0 hit-distance error. The center ROI used 8 primitive candidates; the lower-right corner used 76. A separate shared-diagonal test included clear misses (12/16 pixels in the top-left 4×4 ROI) and also had 0 coverage/ID mismatches. A camera-inside-sphere case and a near-plane-crossing polygon each rejected rasterization and used all-BVH fallback.

The ROI optimization is still explicit: it pays a projected BVH node scan once per render and keeps a center-sample contract. It has not been generalized into a threshold-based automatic choice.

Additional exact-output checks used an 8×8 shared diagonal (12 candidate intersections, 4 BVH fallbacks), a 64×64 rear/nearer-foreground quad pair with different IDs (1406 candidate intersections, 38 fallbacks), 32 coplanar overlapping triangles, two nearly coincident quads separated by `1e-10`, a polygon crossing the camera near plane, and a polygon wholly behind the camera. Every center-reference/raster PFM pair had zero absolute difference. Coplanar/near-depth ambiguity was routed through BVH; near-plane scenes rejected rasterization completely. The different-ID scene verifies that the front primitive wins at overlapping pixels.

## Opaque GGX primary-hit support

The normal `rt_render --camera-center-raster` path now accepts untextured opaque `GGX` materials. Candidate generation only identifies the primary primitive and pixel-center intersection; it does not approximate shading. The existing hit reconstruction supplies point, UV, geometric and shading normals to the unchanged path tracer, so roughness, Fresnel, and denoiser guides still come from the usual material code. Secondary rays continue through the BVH.

A synthetic 64×64 scene with one visible `ggxauto` quad (`color=0.8,0.4,0.2`, roughness `0.32`) and a light quad was rendered at 1 spp, seed 41, max depth 3. The all-BVH `--camera-center` reference and `--camera-center-raster` output had exact equality after `tools/pfm.py::read_pfm`: beauty, albedo guide, and normal guide each had max absolute difference 0 and zero differing components. Both traced 4096 primary pixels; raster reported 1406 candidate primitive tests and 38 BVH fallbacks. This is a correctness check, not evidence of a speedup.

Reproduce by writing this scene to `$env:TEMP/ggx-raster-primary.rt`:

```text
size 64 64
camera 0 0 4  0 0 0  0 1 0  45
material gold ggxauto 0.8 0.4 0.2 0.32
material lamp light 10 10 10
quad gold -1 -1 0  2 0 0  0 2 0
quad lamp -0.5 1.5 0.5  1 0 0  0 0 1
```

Then render each mode with `rt_render.exe $scene out.pfm 1 41 3 --camera-center` or `--camera-center-raster`, adding `--denoise-aov out-guide` to both. Compare beauty and the generated `.albedo.pfm` and `.normal.pfm` files with `tools/pfm.py::read_pfm`.

The GGX check covers a flat quad with an untextured material; the smooth-normal, albedo-map, and normal-map checks below cover imported triangles. Media and linked transport remain outside candidate preflight and use the all-BVH path.

## Smooth vertex normals from imported meshes

The candidate preflight also accepts primitives with authored smooth vertex normals. The raster stage still uses geometric coverage/depth only; after it chooses one primitive, `intersectCpuPrimaryCandidate` recomputes the exact center-ray hit and calls the primitive's existing `shadingNormalAt` and `texcoordAt`. This carries interpolated normals and UVs into normal shading and guide generation without storing them in the raster buffer.

A generated static glTF mesh was passed through `tools/gltf_to_rt.py --pbr-approx`; its single triangle had three distinct vertex normals and UVs, with a constant diffuse base-color factor. At 64×64, 1 spp, seed 41, max depth 3, all-BVH `--camera-center` and raster-primary output matched exactly. Beauty, albedo guide, and normal guide each had max absolute difference 0 and zero differing components. The triangle covered 1100 pixels, all with distinct interpolated normal values after rounding to 4 decimals; 1028 of those pixels had nonzero radiance. The raster run reported 1100 candidate primitive tests and no BVH fallbacks. This is a parity result, not a speedup claim.

The GGX quad and this smooth-normal imported triangle are separate checks: smooth normals are enabled for supported opaque triangle/quad hits. UV is reconstructed for the hit; material albedo and normal maps are checked separately below. Opacity remains excluded because it changes visibility before the opaque hit can be accepted. The glTF converter's PBR approximation remains limited to constant metallic/roughness factors; it does not cover a metallic-roughness texture.

## Per-material albedo maps

Per-material albedo maps are now allowed for supported opaque hits. The candidate still identifies only the primitive. Re-intersection reconstructs the exact hit UV; the ordinary shading path applies the existing per-material UV scale/offset, mip selection, and texture lookup. This lets an imported base-color texture affect both shading and the albedo guide while retaining the existing material and transport calculations.

A generated static glTF triangle with three distinct normals and UVs used a 4×4 sRGB PNG base-color texture, metallic factor 1, roughness factor 0.32, and a supported `KHR_texture_transform` scale/offset. `tools/gltf_to_rt.py --pbr-approx` converted it to the renderer scene and PFM texture. At 64×64, 1 spp, seed 41, max depth 3, all-BVH `--camera-center` and `--camera-center-raster` matched exactly: beauty, albedo guide, and normal guide each had max absolute difference 0 and zero differing components. The triangle covered 1100 pixels, with 1093 distinct albedo values after rounding to 3 decimals; the raster run reported 1100 candidate tests and no BVH fallbacks. This verifies the generated texture and UV transform reach the unchanged shading path; it is not a speedup measurement.

Per-material and global albedo maps use the same exact reconstructed hit UV before the usual material shading; the global map applies only where the renderer's normal shading path already applies it. Opacity is different because it can reject the nearest geometric candidate and expose another primitive.

## Tangent-space normal maps

Scene `normal-map` textures are now allowed for supported opaque hits. The candidate route reconstructs the same exact point, geometric/shading normal, and UV as the regular intersection path; the existing shading code then samples the normal map, builds the tangent basis, and updates both the BSDF normal and denoise normal guide. No normal-map sampling or tangent work was added to raster candidate generation.

For the same imported triangle and textured metallic material above, a 4×4 tangent-space normal PFM was added through `normal-map`. At 64×64, 1 spp, seed 41, max depth 3, beauty, albedo guide, and normal guide again matched the all-BVH center reference exactly (all max absolute differences 0). There were 1100 candidate tests and no BVH fallbacks. The normal map changed 3300 guide components relative to the same scene without the map (max absolute change 0.275344), confirming that mapped normals reached the primary guide. These checks establish output parity for filtered normal-map sampling; stochastic texture options are not separately benchmarked here.

This does not validate every texture format, seam, degenerate UV basis, or material combination; the normal-map check used a finite 4×4 map on one supported triangle with valid UVs and a nondegenerate tangent basis.

## Global albedo maps and opacity fallback

Global albedo maps do not need a separate raster restriction: once the candidate has been re-intersected, its exact `Hit.uv` reaches the same global-map sampling code as the full-BVH path. The preflight restriction was unnecessary for this case and has been removed.

Opacity needs a different rule. After re-intersecting the raster candidate, the primary path applies the existing material UV transform and `sampleOpacity`. An opaque candidate is reused normally. If its sampled opacity is below the threshold, candidate intersection returns failure and the caller runs a full BVH intersection, which can skip any number of transparent layers and find a deeper opaque surface or miss. A transparent candidate is never converted into a clear miss.

The reproducible script `tests/cpu_primary_texture_fallback.py` creates and compares the following 1-spp, seed-41 center renders, including beauty and both denoise guides:

| Case | Candidate tests | BVH fallbacks | Result |
| --- | ---: | ---: | --- |
| Global albedo on a diffuse quad | 380 | 20 edge pixels | Exact PFM parity; albedo guide contains multiple map values |
| Opacity 0.349 in front of opaque back | 650 | 676 | Exact parity; center shows the back surface |
| Opacity 0.350 in front of opaque back | 650 | 676 | Exact parity; center shows the back surface |
| Opacity 0.351 in front of opaque back | 650 | 26 edge pixels | Exact parity; center shows the front surface |
| Two transparent layers in front of opaque back | 650 | 676 | Exact parity; center shows the back surface |
| glTF GGX, base-color texture/UV transform, smooth normals, normal map | 370 | 0 | Exact beauty, albedo-guide, and normal-guide parity |

The opacity PFM stores float32 samples. The authored value `0.350` rounds to `0.349999994...`, below the renderer's double threshold `0.35`, so it follows the transparent fallback path. This is the finite-precision behavior of the existing renderer's comparison, and both center modes agree. The script also verifies that each raster mode actually ran and that the layered transparent surfaces reveal the expected back color.

Run it after building `rt_render` with `python tests/cpu_primary_texture_fallback.py path/to/rt_render.exe`. The fixture is generated in a temporary directory, including a glTF mesh and texture passed through `tools/gltf_to_rt.py`; it does not depend on external assets. These are correctness checks and do not measure a speedup.

## Seeded frame-wide camera jitter

The shared-jitter experiment keeps one sample per pixel but selects one deterministic `(dx,dy)` in `[0,1)²` from a seed-derived RNG, then uses that same offset at every pixel. `--camera-shared-jitter` is the all-BVH reference and `--camera-shared-jitter-raster` is the candidate path. Both use the same seed-to-offset mapping, while the raster builder shifts its coverage tests by the same values. The existing center options and default camera sampling are unchanged. The selected pair is written to the JSON metadata as `camera_jitter`.

```powershell
rt_render.exe scenes/triangles.rt shared-reference.pfm 1 41 4 --camera-shared-jitter
rt_render.exe scenes/triangles.rt shared-raster.pfm 1 41 4 --camera-shared-jitter-raster
```

For seed 41, the shared offset was approximately `(0.0299046115, 0.6993349165)`. On `scenes/triangles.rt`, 64×64, 1 spp, depth 4, the candidate made 2259 primitive tests and no BVH fallbacks. On Cornell it made 3124 candidate tests and 972 fallbacks. Beauty, albedo guide, and normal guide PFM outputs matched their same-offset all-BVH references exactly. A separate 32×32 horizontal silhouette scene placed an edge exactly through this sample; all 32 pixels on the edge row used BVH fallback and the output still matched.

With 16 consecutive seeds on a horizontal edge between rows, accumulated coverage was 0.5 for the edge row. Within each individual frame, all 24 interior pixels on that row had identical coverage: the frame-wide sample introduces perfect correlation along a horizontal edge. Different seeds can provide subpixel coverage when progressive passes are combined, but this is not equivalent to independent per-pixel jitter and can leave coherent patterns. It is a useful explicitly selected path for seed-split accumulation, not a replacement for the default sampler.

Timing includes raster setup in `render_ms`. Two order-interleaved 63-pair runs on the same 64×64 scenes gave raster/reference median render-time ratios of 0.837–0.885 for triangles and 0.944–0.965 for Cornell; wins ranged from 52–63/63 and 47–57/63 pairs. Process-time ratios were closer to parity (about 0.96–0.99 and 0.98). The run-to-run spread and small whole-process difference do not support a general speedup claim. Reproduce parity, edge correlation, and timing with `python tests/cpu_primary_shared_jitter.py path/to/rt_render.exe --bench-pairs 63`.

## Opt-in screen-level raster gate

`--camera-shared-jitter-raster-auto` is a separate experiment that uses the same seed-derived camera offset as `--camera-shared-jitter`. It decides whether to build raster candidates for this frame; if it declines, the pixel loop follows the ordinary shared-jitter BVH path. The gate is off in all existing modes and is not enabled by `tools/progressive.py`.

The current conservative rule is:

1. If the rendered region contains fewer than 1024 pixels, use BVH directly.
2. If the scene has more than one primitive per four region pixels, use BVH directly.
3. Otherwise, trace an 8×8 grid of BVH probe rays at the exact same subpixel offset as the final image. If fewer than 25% hit geometry, use BVH directly.
4. If those checks pass, build the candidate buffer through the projected BVH region selection. The selected primitive count is checked against the same one-per-four-pixels bound before allocation and rasterization.

The thresholds are an opt-in prototype calibrated only against the cases below, not a general cost model. The coverage probe estimates whether primary rays find geometry; it does not predict material cost, overlap, or future scene motion. Sparse but profitable geometry can be rejected, and other shape distributions may still be misclassified. It never changes pixel samples, and each auto result was compared with the same-seed shared-jitter all-BVH image.

| Case | Region pixels | Scene primitives | 8×8 hit probes | Auto raster used | Auto/reference median `render_ms` | Raster/reference median `render_ms` | Auto setup median |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `triangles.rt` | 4096 | 5 | 36/64 | yes | 0.809 | 0.807 | 0.128 ms |
| `cornell.rt` | 4096 | 8 | 64/64 | yes | 0.937 | 0.959 | 0.167 ms |
| 16×16 grid, 512 triangles + light | 256 | 513 | skipped before probes | no | 1.248 | 3.279 | 0.0003 ms |
| 32×32 grid, 512 triangles + light | 1024 | 513 | skipped by shape density | no | 1.072 | 1.395 | 0.0002 ms |
| 64×64 grid, 512 triangles + light | 4096 | 513 | 64/64 | yes | 0.468 | 0.628 | 0.236 ms |
| 64×64 quarter-size grid, 512 triangles + light | 4096 | 513 | 4/64 | no | 1.037 | 0.993 | 0.022 ms |
| 64×64 quarter-size grid, 128 triangles + light | 4096 | 129 | 16/64 | yes | 0.580 | 0.642 | 0.116 ms |
| 64×64, 8×8 ROI, 128 triangles + light | 64 | 129 | skipped before probes | no | 1.424 | 0.959 | 0.0002 ms |

There were 15 rotating-order process triples per case, 1 spp, seed 41, one worker, and exact PFM equality in every reference/raster/auto comparison. Synthetic renders used depth 1; the two repository scenes used depth 4. The two low-resolution `render_ms` ratios are noisy because each render is below 0.5 ms: whole-process auto/reference ratios were 1.046 and 0.969. For the 64×64 quarter-size ROI case, render-time ratio is also unstable, while whole-process ratio was 1.021. The gate's measured cost was 0.0002–0.0003 ms for early rejections and about 0.02 ms for the 4/64 sparse probe. The full 64×64 grid candidate path saved time in this workload; this does not establish a general speedup.

Reproduce the generated scenes, alternating order, same-offset PFM checks, and raw JSON samples with:

```powershell
python tools/bench_cpu_primary_screen_gate.py build/rt_render.exe --pairs 15 --output docs/measurements/cpu-primary-screen-gate.json
```

### Combining independently seeded one-sample frames

`rt_render` currently writes complete images and has no progressive accumulation or resume-history format. A small external harness tests the math by rendering one sample per process, preserving each frame's seed, and accumulating its albedo guide. On a 32×32 horizontal silhouette, 16 shared-jitter frames gave the same 0.5 edge coverage as the 16-spp reference estimate; all 24 pixels in the measured row agreed within each frame (mean within-frame standard deviation 0). IID samples had 0.4765625 mean coverage and 0.4877 within-frame standard deviation. Against an independent 256-spp IID guide, this particular 16-pass shared set had MSE `3.74e-5`, versus `5.18e-4` for the IID set. This is one small edge fixture and seed interval, not a general image-quality result: shared offsets create coherent whole-row changes between passes, while IID creates spatially varying noise.

The test also split the shared sequence into two persisted-style float64 sums and counts, then recombined them; the result matched the full sum exactly on this binary albedo guide. This demonstrates the accumulator arithmetic only. Application-level resume equivalence, metadata/history identity, denoising, and multi-spp raster mode remain unsupported and unverified. Reproduce with `python tests/cpu_primary_shared_jitter_progressive.py path/to/rt_render.exe`.
