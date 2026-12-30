# Kitchen · opaque shader specialization and #99–97

[Raw measurements](kitchen-99.json) · [allocation baseline](kitchen-109.md)

## Shader decisions

Windows Release, RTX 4070 Ti 621.47, 1920×1080 Kitchen, depth four, two walks, balance MIS, DXR two primary draws per walk and Vulkan four per lamp. Per API and seed one resident session with four shader slots, five warmups each, eight alternating blocks of eight GPU timings per slot. Medians of per-seed percentiles in ms. First sweep 42,113,151 then repeat 233,349,457. PFM comparisons use all three linear RGB channels before display. Reference seed 307 from #124. No readback, compilation or scene initialization in timed draws.

| API / slot | P50 | P95 | P99 |
|---|---:|---:|---:|
| DXR original |8.465|9.089|9.311|
| Single Proceed |8.274|8.916|9.070|
| Remove witness branch |8.310|8.848|9.066|
| Both |7.766|8.337|8.478|
| Vulkan original |7.336|8.231|8.493|
| Interior candidate fast path |7.114|7.874|8.105|
| Remove witness branch |7.279|7.960|8.134|
| Both |7.098|7.834|8.086|

Zero changed pixels vs slot 0 for every variant and seed. Mean MSE remains .344166 DXR, .360102 Vulkan. JSON delta compares to slot 1, max_delta_base to slot 0. Adopt both optimizations in the Kitchen mars109.py launcher, with --original-kernel to disable them. Its independent seed 509 smoke run loads only one chosen shader. Vulkan P95 was 22.61 ms there, so do not interpret the resident sweep as a tail guarantee.

* DXR uses one Proceed only for forced opaque triangle queries that skip procedural primitives. Alpha, linking, OMM and clustered paths retain the loop. This is a source-level simplification. No SASS attribution.
* Vulkan reuses the existing lean-motion endpoint check independently. If the candidate cannot be a near receiver or the sampled emitter endpoint, confirm without fetching the triangle's primitive ID. Retain the full exception test for both endpoint bands.
* Both compile away optional shadow blocker reuse when the measured profile does not request it. Never substitute this preset for scenes requesting shadow history. The host still builds generic shaders for other workloads.

## #99 and #98

Read updated #99 discussion including dirty-tile notification. This test studies cross interpolation of visibility, not the notification protocol. Kitchen diagnostic camera lattice, lamp295, opaque OBJ geometry, 38 partially visible receivers selected by a 4×4 pilot. Each sample segment runs from a slightly offset receiver to the quad. Use the homogeneous basis (u,v,corner−receiver). Reject BVH boxes outside the six pyramid planes by extrema of linear forms. Clip triangles to segment parameters [1e−6,.99999], divide by depth, intersect 128 row centers, union shadow intervals and integrate visible length. Check 128 midpoint columns per row against closest-hit BVH traversal. Only the visibility term is integrated. No BSDF, transparency or nonuniform emission. Finite tolerances and tangencies are not certified.

622,592 visibility comparisons, zero mismatches. Pruned and exhaustive projection agree bytewise for the first four receivers. Exhaustive projection over 1,443,517 triangles was slow (261–347 ms per receiver with heap allocation, 95–126 ms with stack scratch). Median pruned candidate count 21,058. Initial pruned projection took 537 ms total with per-triangle vector allocations. Two stack arrays of five vertices suffice for clipping a triangle by two parallel planes. Three separate runs with the final version had median totals 206.28 ms projection and 2026.60 ms point traversal, about 9.82× for this dense CPU diagnostic. The projection timer includes mask expansion and buffered row writes. Both timers exclude scene load, shared BVH construction and receiver selection. Files match across runs. This is not a GPU or full-render speedup. Raw rows are x, y, mismatch count, continuous horizontal fraction, grid fraction, projection ms, traversal ms, candidate triangles.

For #99 unfold receiver vs 16,384 point values or 128 row integrals. SVD rank at 1% relative Frobenius loss falls 38 → 31. A two-dimensional adaptive cross with cap eight still has unseen RMSE .579 → .239 and integral error .244 → .047. A single isolated spot escapes all pivots. No adoption. Dense oracle generation is charged separately from the simulated row/column query counts. Higher-dimensional tensor trains remain open.

## #97

Vulkan seed 42, original shader, ABBA launches, eight warmups then 64 static and 64 translated frames. Mean of run medians for GPU raster plus shading. Full-ray vs raster primary hybrid is 7.600 vs 9.249 ms static and 7.399 vs 9.157 ms moving. Hybrid raster itself takes about 2 ms. Static MSE .26476 → .30851, 754,465 pixels differ, max channel difference 16.015. Reject for Kitchen. No attribution to raster precision alone. Raw columns are GPU, wall and raster ms. Screen-space secondary reuse, surface cache, motion quality and Bathroom remain open.

## Reproduction

~~~powershell
$e='experiments/renderer-performance'
python "$e/screen114.py" out/shader99 --shader99
python "$e/screen114.py" out/repeat99 --shader99 --repeat99
python "$e/mars109.py" out/mars109 dxr --seed 509
python "$e/mars109.py" out/mars109 vulkan --seed 509
python "$e/hybrid97.py"
clang++ -std=c++20 -O3 "$e/lines98.cpp" -o out/lines98.exe
out/lines98.exe out/interiors/kitchen/kitchen.rt out/plain98.bin all
out/lines98.exe out/interiors/kitchen/kitchen.rt out/stack98.bin
python "$e/cross99.py" out/stack98.bin out/plain98.bin
~~~

Use #109 assets and pilot files. The all option checks the first four receivers. Sub1 remained at 286f7942. Outstanding changes relative to 89be7251 remain unreviewed.
