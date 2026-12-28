# #85 CPU BVH8 leaf occupancy

Experimental switch: --single8 --bvh-lean --bvh-occupancy. Static local
BVH8 only. No GPU, node-level, refit, or moving-object claims.
This is a triangle-domain experiment inspired by the issue, not a
reproduction of a ray-box paper.

## What is skipped

For edges u,v, put a=u·u, b=u·v and c=v·v. For a plane hit relative
to the first vertex w, choose x=w·u and y=w·v. The triangle projects
to (0,0), (a,b), (b,c). Intersect the 8×8 cells of its bounding rectangle
with the three half-plane tests U=cx-by >= 0, V=ay-bx >= 0 and
U+V <= ac-b². Use the maximum excursion of each linear form from the
cell center. A cell is empty only when a whole padded cell fails a test.
The three tests may overestimate occupancy.

Store a 64-bit mask and four float normalization coefficients (24 bytes
per leaf). Pad cells by 0.0001 cell for coefficient rounding. Use the
ordinary path for ill-conditioned or extreme scales, points outside the
grid and non-triangles. Rounding protection is empirical, not a proof.
In particular, the reference uses rounded dot products and divisions.

The ray/plane and two dot products are still computed. Only the subsequent
Gram matrix, barycentric coordinates and triangle bounds can be skipped.
The side array and index arithmetic cost time. Keep the option off by
default. The primitive and box counters include the same visits as before.

## Verification

MSVC x64 Release, i7-13700KF, 16 workers, tile 16, 1920×1080, 1 spp,
seed 42, depth 4. From a VS developer prompt, with converted rooms under
out/interiors and the Release rt_render executable:

~~~text
cl /O2 /EHsc /arch:AVX2 /std:c++17 /Iinclude experiments/renderer-performance/occupancy85_test.cpp /Foout/occ.obj /Feout/occ.exe
out/occ.exe
python experiments/renderer-performance/occupancy85.py out/ser-config/Release/rt_render.exe --repeat 5
python experiments/renderer-performance/occupancy85.py out/ser-config/Release/rt_render.exe --repeat 7
~~~

The scalar differential test covers 2,000,000 rays including nearly collinear
edges, parallel rays, vertices and grid boundaries. 381,228 hits, 150,977
early rejects and no observed hit or distance differences. Each room run
compares PFM SHA-256 in OFF/ON/ON/OFF order. Resident medians exclude
initial load and BVH construction. No independent Mitsuba comparison.

| Room | Box tests | Primitive visits | Mask queries | Early rejects | Extra bytes |
|---|---:|---:|---:|---:|---:|
| Bathroom |841154732|35954361|27459255|3169032|14205720|
| Kitchen |826588846|25917794|22306708|2973177|34639056|

| Room | OFF → ON ms (10 samples each) | OFF → ON ms (14 samples each) |
|---|---:|---:|
| Bathroom | 550.18 → 568.66 (+3.4%) | 561.62 → 590.07 (+5.1%) |
| Kitchen | 525.77 → 502.45 (-4.4%) | 496.67 → 514.14 (+3.5%) |

PFMs were byte-identical within each room in both trials. Kitchen's initial
speedup did not repeat. The early exits eliminate 11.54% and 13.33% of
mask queries, but adding 24 bytes to the 80-byte lean leaf footprint and
computing the lookup can outweigh the work saved. Hardware cache counters
were not collected. No stable speedup was established.
