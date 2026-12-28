# #85 — CPU BVH8 branch masks

This opt-in experiment tests a projected interval per internal child.
It is independent of [the triangle leaf mask](occupancy85.md).
Use --single8 --bvh-lean --bvh-branch-mask on a static AVX2 scene.
The option enables the existing --interval8 ray preparation. Unsupported
rays take the original fallback. No change to DXR, Vulkan or default flags.

## Algorithm and costs

In reverse parent-first order, merge the projected intervals of descendant
leaf boxes for x±y, y±z and z±x. For a given direction, score an internal
child by the fraction of its projected bounding interval eliminated by
the tighter union envelope. Score only lanes trimming at least 25%.
Keep the axis with the best total. Skip the extra load and test unless
a qualifying lane actually passed the box test, then test all eight
lanes together. This heuristic is not a probability.
One selected node costs 64 extra bytes (eight lower and eight upper bounds).
A four-byte index and four-byte lane mask fit the existing alignment padding. Build scratch uses
six double endpoint pairs per compact node and is released before rendering.

Example: a branch enclosing two small boxes centered at (-1,1) and (1,-1)
has a large square XY footprint, but all descendants lie near x+y=0.
Intersect the ray with the normal box first. If its surviving parameter
interval never enters the padded diagonal slab, clear the entire child
bit before ordering and pushing work. Direct leaf lanes are unconstrained.
The projection cannot remove holes between disjoint ranges on the same axis.

The mask uses eight AVX2 float lanes and a single vector division prepares
the six diagonal reciprocals. Near-parallel projections are disabled.
Bounds round outwards, origins include a radius for cancellation, and
interval comparisons include relative slack. Surviving entry distances
are unchanged. The single-ray interval stack now stores its existing
float entries directly (8 instead of 16 bytes per pending child).
These guards and differential tests are empirical, not a proof that
every floating-point input gives identical traversal.

## Reproduction

MSVC x64 Release, i7-13700KF, 16 workers, 16-pixel tiles, 1920×1080,
1 spp, seed 42, depth 4. Compare each API-independent CPU image by PFM
SHA-256. Base is the ordinary --single8 --bvh-lean double-precision
four-lane box kernel. SIMD adds --interval8. Branch enables both SIMD
and the new mask. Two processes per mode in forward then reverse order,
seven resident measurements per process. Timings exclude scene load,
building and writing. Run from a VS developer prompt.

~~~text
cl /O2 /EHsc /arch:AVX2 /std:c++17 /Iinclude experiments/renderer-performance/branch85_test.cpp /Foout/branch85.obj /Feout/branch85.exe
out/branch85.exe
python experiments/renderer-performance/branch85.py out/ser-config/Release/rt_render.exe --repeat 7
~~~

Synthetic test: 2,000,000 lanes across six projections. 134,093 lanes
hit a descendant box in the scalar double test, none lost. 263,349
parent-box candidates removed. Includes rays parallel to the diagonal,
thin bounds, short segments, offsets and corner hits. No dynamic geometry,
GPU, full-suite or Mitsuba validation.

## Final measurements

| Scene | Base ms | SIMD ms | SIMD + mask ms | Mask vs base | Mask vs SIMD |
|---|---:|---:|---:|---:|---:|
| Bathroom |558.46|538.55|524.30|−6.12%|−2.65%|
| Kitchen |515.78|456.33|495.91|−3.85%|+8.67%|

The combined mode had a 510–704 ms range in Bathroom and 463–528 ms
in Kitchen. The two processes per mode are not enough to infer stable
small differences. Leave the mask opt-in. Kitchen favored SIMD alone.
Mean custom build times (base / SIMD / combined, ms) were 1220/1312/1251
and 3038/3108/3112. Do not infer cold-start gains from resident medians.

| Scene | Extra resident bytes | Mask queries | Rejected branches | Box tests SIMD → combined | Primitive tests SIMD → combined |
|---|---:|---:|---:|---:|---:|
| Bathroom |655104|14790331|2956379|841212986 → 823730226|35973792 → 35973784|
| Kitchen |1883200|13295800|2355057|826711375 → 814395908|26053390 → 26053386|

Most rejected branches would also have failed their next-level box tests.
The mask saves traversal work, hardly any direct triangle tests. The wider
float intervals admit slightly more primitive visits than the base kernel
(35954361 and 25917794). PFM hashes were identical in all six runs per scene:

- Bathroom 5564a0c5ffe68346cb08194160ee1e01d90884d593e0ba2358f585ed71e01102
- Kitchen 026c5de69fd1d8e590fec9831bf01ace076803b1ad390d6a23a9f2669316b272

A preliminary version with a total trim threshold of 0.20 and no lane
gate made 66817496 and 61837012 queries. Applying the 25% per-child gate
reduced that cost by 77.9% and 78.5%. The axis choice also changes. The
earlier version rejected 2443110 and 3691638 branches, respectively.
