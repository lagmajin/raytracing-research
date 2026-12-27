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

## Limits and next step

This experiment reports primary/shadow ray counts and pixel error, not wall-clock speed. Rasterization cost, especially scanning every primitive's projected bounds, has not been measured or optimized. The current scene test has a high miss/ambiguous fallback share; further benefit depends on visible supported geometry covering many pixels and on a tiled or bin-based raster implementation making setup cheaper than the saved BVH work.

The output excludes stochastic camera jitter, depth of field, textured or normal-mapped shading, transparent visibility, indirect transport, and production MIS. Exact edge handling is deliberately delegated to BVH. Next, compare against a production-compatible deterministic primary sample mode and measure total CPU time before treating the ray-count reduction as a performance gain.
