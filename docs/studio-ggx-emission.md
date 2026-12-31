# Directional GGX compensation and emission accounting

Repeat [the 256 spp comparison](studio-highlight-transport.md) with
1692df0 as baseline, same frame, seed, 17 lights, optics and 12 spp
production settings. RTX 4070 Ti 621.47, 1920x1080, Release. Recompile
both quality-glass and light-layer shader variants. Old layer files cannot
recover the new diagnostic. Re-render instead.

## Separate measurement from transport changes

The original explicit-light partition is unchanged. Emissive texture
hits contribute to beauty but are not selectable analytic lights.
Capture their linear RGB after two or more scatters in the three unused
alpha channels of the direct, albedo and normal planes. Apply the same
per-pixel sample normalization as the light layers. No new GPU planes,
no new readback, three extra RGB arrays when decoding on the host.
Light Mix still adds remainder once. The expanded transport partition
is aov_direct + transport_indirect + transport_other. It still leaves
camera and first-continuation emission in other, unlike Cycles. Do not
add both partitions together. The new diagnostic is opt-in in the CLI:

~~~text
python experiments/renderer-performance/compare_studio_transport.py passes.exr capture --layer Completo --scene native.rt --include-indirect-emission
~~~

|Mean linear Y|Explicit bounced|Indirect emission|Combined indirect|Other after split|
|---|---:|---:|---:|---:|
|Cycles|n/a|n/a|.00536363|.00058229|
|Previous DXR + instrumentation|.00442927|.00049141|.00492068|.00061500|
|Directional DXR|.00443151|.00049151|.00492302|.00061497|
|Previous Vulkan + instrumentation|.00442339|.00049242|.00491581|.00061495|
|Directional Vulkan|.00442557|.00049251|.00491808|.00061492|

Most of the apparent reduction from 17% to 8% is classification.
The shader itself adds only about .0000023 to indirect Y. The new
partition recomposes within 4.77e-7 DXR and 2.39e-7 Vulkan maximum
absolute RGB. The reference is finite and a single seed is insufficient
to infer remaining bias.

## White furnace

Read [Turquin on multiple scattering](https://blog.selfshadow.com/publications/turquin/ms_comp_final.pdf)
as background. No external implementation used. Run
python experiments/renderer-performance/ggx_escape.py to reproduce the
independent fit. Integrate the Smith exit masking factor for reflected
visible normals, with zero contribution below the horizon. At slope
alpha=1 the single-scatter escape is 2(1-ln 2)/(1+N.V). Enforce this
endpoint in a polynomial in alpha and alpha/(alpha+N.V). Fit 32x34
directions with 128x128 quadrature and check 25x26 with 256x256.
For unit reflectance the old .45 alpha loss model had mean absolute
furnace error .10952. Rounded CPU float32 fit with clamp gives .00740,
range -2.43% to +3.49%. This is a numerical sanity check, not a proof
or a GPU error bound. The view-dependent geometric series remains
approximate, is not reciprocal, and can slightly exceed unity.
Color and layered dielectrics do not have unit white-furnace targets.

## Matched GPU comparison

|API|Linear RMSE before / after|Peak before / after|Excess pixels before / after|Blue left third after|
|---|---|---|---|---:|
|DXR|.056641 / .056576|9.528 / 9.403|548 / 543|.057979|
|Vulkan|.056586 / .056521|9.532 / 9.407|547 / 542|.057986|

|API|Previous dispatch ms|New dispatch ms|
|---|---|---|
|DXR|97.309, 91.647, 92.178|94.289, 91.361, 92.817|
|Vulkan|112.368, 112.127, 110.264|114.876, 109.299, 110.480|

Alternating old/new/new/old/old/new with reversed API order each round.
All four final linear films byte-matched their quality captures. Retain
for better directional response, not a demonstrated speedup. No claim
of bitwise cross-API parity or full Cycles material compatibility.
