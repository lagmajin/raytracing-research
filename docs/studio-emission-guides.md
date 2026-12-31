# Conditional textured-emission guiding (experimental, off by default)

Run blender_geometry.py with --studio --studio-emission-guides in addition
to the [previous export settings](studio-ggx-emission.md). Requires the
supported Studio atlas emission branch, active UVs, and four or more
analytic sources for sidecar space. Source 0 preserves the lens, source
1 axis W lanes hold -1701 and the number of groups. Each pair of subsequent
source records holds one XYZ center and RMS radius in the axis W lanes.
No new analytic sources, AS or GPU storage. Disabled exports keep legacy
records. Export adds a luminance image per emitting material, centroid
list and recursive weighted splits. Centroids can miss tiny UV islands.

Choose one group uniformly, then mix its cone with cosine sampling at
eligible diffuse vertices. Both proposal densities are evaluated conditional
on the same group. Each conditional estimator covers the upper hemisphere
through the cosine component, so no extra group-count multiplier is due.
Use normal ray traversal and the existing hit contribution. This is
continuation guiding, not a second direct-light estimator or full mesh NEE.

Run check_emission_guide.py for packing and nine CPU sampling checks.
For a front-facing cone with 1-cos(theta)=.001 and black surroundings
the estimated variance ratio was .01382 over one million draws. This
simplified experiment omits visibility changes and competing radiance.

## Matched capture

Junkshop, same RTX 4070 Ti, build, 12 spp and 256 spp Cycles reference
as the previous study. Export hashes matched for RT, OBJ and PFM inputs.
49,108 emitting centroids yielded seven groups. The two last OFF films
matched the prior build byte for byte. Within each API the camera,
direct lights and geometry stayed fixed.

|API|Guide|Nonzero indirect emission pixels|Linear RGB RMSE|GPU dispatch ms|
|---|---|---:|---:|---|
|DXR|off|11433|.056576|155.030, 92.465, 89.825|
|DXR|on|14343|.056608|156.774, 93.200, 99.310|
|Vulkan|off|11472|.056521|108.987, 111.938, 108.793|
|Vulkan|on|14398|.056553|113.351, 115.987, 114.534|

Three runs each, OFF/ON/ON/OFF/OFF/ON with alternating API order.
Count nonzero RGB maxima in indirect_emission per pixel. This measures
coverage, not variance. More hits did not improve overall error and median
times increased. Reject default adoption on both backends. Empty guide
tables leave the original sampling sequence unchanged. Test localized
visibility and contribution gating before considering another rollout.
