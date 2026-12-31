# Studio light attribution and mapped dielectric continuations

## What changed

The low-sample Studio tree draws two candidates through 8 spp. The second
proposal used to overwrite the lamp ID even when the first proposal won.
Direction, distance and energy were already from the winner. Preserve the ID
alongside them for Light Mix, routing and visibility history. No additional
shadow ray. A one-proposal control is available via RT_STUDIO_SINGLE.

The Blender exporter now accepts identity Mapping nodes between active UV
and a tangent normal image. It does not interpret a disconnected Mapping
input as UV. Explicit generated coordinates and non-identity transforms
are unsupported here. Do not invert green a second time after OBJ conversion.
For integral reductions the CLI now averages linear RGB in strips before
packing surface maps. Use --studio-texture-filter point for the old sampling
grid. Re-export old atlases. This option does not change emission guide
inputs, transmission masks, the separate glass atlas or nonintegral scales.
It is a prefilter, not a full footprint model such as
[LEAN Mapping](https://userpages.cs.umbc.edu/olano/papers/lean/).
Normal variance and nonlinear shader response are not preserved exactly.

The following are independent opt-in CMake experiments unless noted.

* RT_STUDIO_CORRELATED_OPAQUE changes GGX direct evaluation, continuation
  and the directional escape fit together. With v=N.V, l=N.L and
  s(t)=sqrt(alpha²+(1-alpha²)t²), the visible-normal weight is
  l(v+s(v))/(l s(v)+v s(l)). See [Heitz on masking](https://jcgt.org/published/0003/02/03/).
  The multiple bounce compensation is still a geometric-series approximation.
* RT_STUDIO_DIRECTIONAL_ALBEDO implies correlated masking and integrates
  the Schlick tail approximately for dielectric attenuation. Run
  experiments/renderer-performance/ggx_directional.py --fit to refit and
  test against a second visible-normal grid. At alpha=1 the directional
  loss is v log(1+1/v). Over the test grid, F0=.04 mean absolute error
  .00176, maximum .01599. This checks the numerical approximation, not
  equivalence to the material system in Cycles.
* RT_STUDIO_LOBE_IMPORTANCE uses the maximum base channel for continuation
  selection. Given interface fraction F and base amplitude b, sample specular
  with q=min(.9,F/(F+(1-F)max(.05,b))) for F in (0,1) without SSS.
  Multiply the sampled glossy response by 1/q and diffuse by (1-F)/(1-q).
  Direct lighting retains the original mixture. This identity concerns
  the lobe draw, not other filters, termination or adaptive sampling.
  Under constant illumination with white diffuse and F=.999 the .9 cap
  can introduce variance where the old draw had none. Keep this optional.

## Measurement protocol

Junkshop, 17 analytic lamps, 1920×1080, Blender 4.3 OptiX 256 spp,
depth 3, frame 1, no denoise. Studio depth 5 with terminal emission,
native hair, same geometry, camera and WFL, 512 surface tiles. Rebuilt
atlases by matching the previous export by SHA-256. No scene names in the
new logic. RTX 4070 Ti, driver 621.47. Baseline 83faf9b with the reflection
path configuration from [the previous study](studio-emission-guides.md).
Receiver guide 3, transmission, Cycles glass, reflection bypass, glass MIS,
glass path type and terminal emission enabled. Suffix shares DXR 656,348
and Vulkan 691,361, terminal selection AUTO. Requested spp, not a count of
fully traced paths. 64 is the upper bound in this Wavefront route.

Run blender_reference.py SCENE lamps.exr --samples 256 --depth 3 --passes
--light-groups SCENE.wfl in standalone bpy. Then run compare_light_groups.py
lamps.exr --layer Completo CAPTURE.pfm.layers [...] for captures from
resident.transport. Matching uses unique type and position in world space,
not object names. Only use the WFL from the same export. A group includes
both direct and bounced light. Combined RGB vs the previous ungrouped
Cycles capture had RMSE 1.81e-6 and max absolute difference .00201.
All beauty comparisons keep the original ungrouped reference.

At 8 spp, sum over lamps of absolute differences in spatial mean linear Y
vs Cycles fell from .018245 to .001851 on DXR and .018247 to .001845 on
Vulkan. For lamp 1, .02304 became .01411 (reference .01479). Beauty PFM
was byte identical within each backend. Summing the 17 individual RGB
layers before and after the fix differed by at most 2.59e-6 from FP32
accumulation order. This is not a tenfold reduction in final image error.

## Surface export ablation

48 spp. Linear RGB RMSE and display MAE in 8-bit codes, Filmic Medium
High Contrast with authored curves. Each entry is DXR / Vulkan.

|Export|RMSE|Display MAE|
|---|---:|---:|
|Previous|.037661 / .037666|6.840 / 6.840|
|Identity UV normal support|.037405 / .037400|6.527 / 6.528|
|Additional Y flip, rejected|.040672 / .040683|6.772 / 6.773|
|Identity UV + linear box|.036802 / .036909|6.301 / 6.300|

The strip implementation and a direct float reference produced identical
PFM hashes for all 33 tested atlases. In alternating bake runs, 16.40 and
18.09 s vs 48.82 and 51.47 s including hash checks. Comparison is between
two box implementations, not against point lookup or total scene export.

## Shader ablation

48 spp with corrected atlases. Three independent launches in rotating
order. Median GPU ms (DXR gpu_dispatch_ms, Vulkan workload_ms), then
linear RMSE from first capture. No host startup, readback or file I/O
in these GPU metrics. AOV runs separate. Each API has its own timing scope.

|Model|DXR ms|VK ms|DXR RMSE|VK RMSE|
|---|---:|---:|---:|---:|
|Previous shader|423.71|490.58|.036802|.036909|
|Correlated|416.04|489.58|.036699|.036806|
|Lobe importance|425.58|479.83|.036146|.036164|
|Correlated + importance|425.33|489.84|.036048|.036068|
|Directional albedo incl. correlated|419.98|486.67|.037656|.037966|

Directional albedo improved display MAE to 5.877 / 5.876 but overshot
mean Y (.05242 vs .05115) and lost HDR accuracy. Keep it experimental.
Fastest medians overlap other runs. Separate measurement blocks drifted
substantially, so do not infer speedup by comparing times across blocks.

## Transport residuals

With correlated masking and lobe importance at 48 spp, direct mean Y is
.043362 / .043363 vs Cycles .045202, about 4.1% low. Indirect is
.005451 / .005465 vs .005364, 1.6% / 1.9% high. Other contributions
are .000664 vs .000582. No global exposure correction. The total from
lamp 5 (point) is .015447 / .015450 vs .015407. Lamp 1 (area) is
.014012 / .014017 vs .014791. Lamp 17 (blue background) is .005976
on both vs .006542. This isolates which groups differ, not whether
the discrepancy originates in their emitter model, visibility or materials.

## Paired confirmation

Separate block, alternating order, three launches per row and variant.
Previous export and previous shading vs box + mapped normals + correlated
masking + importance. Both use the lamp ID fix, inactive above 8 spp.
Median GPU milliseconds and median tool-reported elapsed milliseconds
to PFM (not OCIO display development). RMSE is first paired capture.
Display MAE is a separate render with the same settings. The largest
linear RMSE between those paired and display-input Studio renders is
.000213 DXR and zero Vulkan. No time-based sample budget.

|API|spp|GPU before → after|Elapsed before → after|Linear RMSE|Display MAE|
|---|---:|---:|---:|---:|---:|
|DXR|12|120.501 → 113.762|5728 → 4899|.048990 → .047457|7.895 → 7.373|
|VK|12|133.668 → 133.521|7952 → 8035|.048917 → .047457|7.894 → 7.373|
|DXR|64|545.524 → 549.575|5146 → 5283|.037000 → .034352|6.740 → 6.084|
|VK|64|630.140 → 632.104|8408 → 8550|.036989 → .034371|6.740 → 6.084|

DXR 12 spp GPU ranges were 115.029–121.055 and 113.211–123.818.
The median improvement is not proof of repeatable acceleration.
The 64 spp medians slightly regressed. Keep shader options off by
default. Adopt the exporter changes and correct lamp bookkeeping.

Checks: standalone bpy tests/studio_blender_maps.py, Python
tests/studio_lamp_identity.py (128×96 and --full-hd, 8/9 spp RGB lamps, neutral receiver,
a strand behind the panel for the native path), and the GGX audit.
The low-resolution DXR test caught stale non-checker binaries: rebuilding
only the checker variants is insufficient. Compiled generated DXC and
glslang variants for both shader experiments. No full test suite or
hairless Studio validation. The native path currently requires a strand
suffix. Issues 138 and sub1 22 unchanged, sub1 a2a05462 not promoted.
