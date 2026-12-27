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

The executable now warms both paths, then measures 21 paired renders. Full-ray and hybrid order alternates on every pair. Hybrid timing includes rasterization, sphere-mask construction, fallback intersection, direct shading, and shadow rays. Full-scene/BVH construction and scene loading are outside both timed regions. Both paths allocate the same output image. Results below summarize three separate process runs; each process reports the median of its 21 pairs. The Release configuration was used.

| Scene | Primary rays: full → hybrid fallback | Median full → hybrid (ms) | Median paired hybrid/full | Hybrid faster pairs |
| --- | ---: | ---: | ---: | ---: |
| `scenes/triangles.rt` | 4096 → 1844 | 0.753 → 0.515 | 0.682 | 21/21 in each process |
| `scenes/cornell.rt` | 4096 → 1065 | 1.095 → 0.694 | 0.632 | 21/21 in each process |

To estimate a loss boundary, copies of `scenes/triangles.rt` were given one additional red sphere at `(0.35, 0.8, 2.5)`. The sphere size changes which pixels need exact primary fallback; its bounds are deliberately conservative.

| Added sphere radius | Hybrid primary fallback pixels | Hybrid/full median paired ratio | Interpretation |
| ---: | ---: | ---: | --- |
| 0.48 | 3696/4096 (90.2%) | 0.968 | Small measured gain remains |
| 0.50 | 3789/4096 (92.5%) | 1.018 | Near parity; slight regression |
| 0.54 | 4067/4096 (99.3%) | 1.061 | Raster setup is mostly wasted |

In this synthetic scene, the measured crossover is between 90.2% and 92.5% primary fallback. A 64×64 scene with a sphere crossing the camera near plane used all 4096 BVH primary rays and measured a 1.067 paired ratio, because hybrid setup quickly rejected rasterization and then fell back for every pixel. These are small CPU timings and the exact boundary depends on geometry, BVH cost, visibility distribution, and machine; they are not a universal threshold. The ordinary triangle and Cornell scenes are well below the measured fallback boundary and both showed a repeatable reduction in total harness time.

## Limits and next step

This prototype's timing is for its shared one-bounce direct-light harness, not `rt_render`'s production path tracer. It reports CPU harness time, primary/shadow ray counts, and pixel error; it does not measure GPU performance. Rasterization scans each primitive's projected bounds, so scenes with few saved primary rays can lose even when output remains exact.

The output excludes stochastic camera jitter, depth of field, textured or normal-mapped shading, transparent visibility, indirect transport, and production MIS. Exact edge handling is deliberately delegated to BVH. Next, compare against a production-compatible deterministic primary sample mode and measure total CPU time before treating the ray-count reduction as a performance gain.
