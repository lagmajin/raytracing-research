# Hair-oriented rejection and density-adaptive BLAS

Windows MSVC Release, RTX 4070 Ti driver 621.47, Junkshop normal.rt + WFL, 17 lights, 51,328 strand primitives, 1920×1080, adaptive 12 spp setting, depth 4, seed 42. Six resident frames, one final linear PFM, no denoiser. Median of GPU timestamp intervals 2–6 per launch. Peak dedicated WDDM bytes sampled for each renderer process including setup at about 10 ms intervals. Short spikes can be missed. Comparisons below use the existing fixed 4096 spatial layout (forest, 13 BLAS), not the slower single BLAS (selected).

## Reproduction

```
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/obb17a resident selected forest obb density density-obb density-obb density obb forest obb-count density-obb-count
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/obb17b resident selected forest density8192 density2048 density16384 forest
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/obb17c resident selected forest obb-lite obb density density-obb density-obb-lite forest obb-lite obb-count obb-lite-count density-obb-count
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/obb17d resident selected forest density8192 density8192 forest
python experiments/renderer-performance/check_fiber_obb.py
```

[Raw timings and errors](measurements/obb17.csv). A was an initial screen of the unguarded three-axis predicate, preserved for transparency. Repeating A at HEAD uses the corrected guard. B sweeps the leaf limit. C measures the corrected predicates; the affected DXIL checker and plain variants were explicitly recompiled, as well as the Vulkan build. D repeats the 8192 limit in reverse order. Results are grouped by the existing WDDM load classifier. Unknown load is not pooled with stable launches. Do not compare across loads. No changes to scene, convergence or quality thresholds.

## Algorithms

* Density bins each strand midpoint on each axis, evaluates 11 splits per axis using the sum of child centroid-box surface areas weighted by primitive count, and recurses until each batch fits the requested leaf cap. Avoid splits smaller than one eighth of the node, and use equal halves for coincident centroids. Proxy bounds only guide placement; hardware receives original conservative AABBs. Density caps 2048/4096/8192/16384 gave 36/19/10/4 BLAS. The 4096 split ranges from 1493 to 4072 strands. Packing and build costs are outside resident timing.
* OBB is a shader-side test after hardware AABB traversal. Test an infinite ray line against the oriented rectangular prism enclosing each finite cylinder. In its local frame the three separating axes are cross products with the ray direction. The lite variant tests one axis with a circumscribed-square support bound. Neither reduces primary or shadow ray issuance. Savings are candidate cylinder solves, not RT core traversal or a guaranteed reduction of issued SIMD instructions.
* The first guard inflated box extents but could still fail when projected speed approached zero. The corrected version also pads the projected comparisons. A separate CPU float32 model checked 200,000 constructed hits, including tangencies, endpoints and parallel rays. No false exclusions after the fix. This is a numerical check, not a proof for arbitrary inputs, float contraction, world coordinates or hardware.
* Diagnostic routes collect logical shadow candidates, rejected candidates and accepted roots in a separate per-pixel plane. They omit the DXR adaptive shadow cutoff, so totals are not counts of the production timing runs. Earlier opaque termination or a different traversal order can change total candidates and roots. Timed runs have no counter output.
* CLI options: --fiber-blas density --fiber-leaf 8192; --fiber-shadow obb or obb-lite. For the DXR adaptive guard use obb-stable or obb-lite-stable. Ray Studio exposes density and the two OBB options in offline WFL Production. No scene name or adapter test in the algorithm.

## Decision

No new default. The existing spatial policy remains in place. In the low-contention C comparison (means of launch medians, peak MiB), 13-BLAS forest vs 3-axis OBB vs density vs density with OBB:

|API|Forest|OBB|Density|Density + OBB|
|---|---|---|---|---|
|DXR|189.03 / 1014.25|212.41 / 1014.25|190.41 / 1014.32|222.22 / 1014.32|
|Vulkan|199.91 / 1453.20|213.05 / 1421.20|210.12 / 1421.33|229.39 / 1421.33|

Only forest has two launches in these columns. Differences in peak allocation may include driver noise. Lite alone took 192.37 ms DXR and 211.09 ms Vulkan (another Vulkan launch at 210.65 ms was classified as transitional). Combining lite with density took 197.68 ms DXR and 390.40 ms Vulkan, the latter an unexplained outlier. No claim of universal slowdown. For D the paired forest vs density8192 was 185.44 vs 185.05 ms DXR, 195.48 vs 203.10 ms Vulkan. This does not meet the repeatable 3% adoption margin. The full linear image was identical to selected within each batch/API for every timed launch. Single BLAS is an image control, not the performance target.

|C shadow diagnostic|Tested|Rejected|Roots|
|---|---:|---:|---:|
|DXR OBB|775138745|739299321|23230004|
|DXR lite|775138745|732329591|23230004|
|DXR density OBB|830829974|791721121|25746975|
|Vulkan OBB|774196385|738397889|23200278|
|Vulkan lite|774196385|731433140|23200278|
|Vulkan density OBB|829727785|790667634|25711814|

The OBB predicates add arithmetic and branches to all candidates. Higher rejection did not offset their cost on this workload. No warp or register measurements were taken. Renderer #138 and sub1 #22, sub1 main ff7dac8d unchanged. Volume integration work not used for this test. No external implementation imported or source checkpoint advanced.
