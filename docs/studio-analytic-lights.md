# Studio lighting and texture interpretation

## Daylight guide and diffuse image curves

```
python tools/render.py scene.blend daylight.png --size 1920 1080 --backend vulkan --spp 48 --depth 5 --studio-analytic-lights --studio-emissive-surfaces --studio-window-guide
```

Use dxr for the other backend. The guide is opt-in. A fresh Blender
export is needed. No change to the sun's strength, exposure or color.

* The exporter selects the largest thin axis-aligned bound of a single-slot
  sky mesh. At least six lamps and free W lanes in lights 3–6 are required.
  Otherwise the exporter reports an inactive guide. The -1831 marker is
  followed by the center, half extents, and one-based dominant area lamp.
* For a primary diffuse continuation, mix cosine and uniform window area
  proposals with probability based on the projected solid angle proxy,
  capped at 37.5%. Evaluate both densities for either proposal. The nearest
  actual hit still determines transport, including blinds and frames.
  This simplified proposal does not implement the luminance tables in
  [Portal-Masked Environment Map Sampling](https://www.benedikt-bitterli.me/pmems.html).
* For ordinary direct lighting use a shifted low-discrepancy sequence.
  At the first surface allocate 12.5% to 37.5% to the area light of largest luminance times area if present
  and the remainder uniformly across all lights, including that area light. This
  avoids scoring every lamp per draw. The fallback with no area light is
  uniform. The inverse discrete probability is applied before clamping.
  The result with clamps is biased and depends on the proposal. Do not
  interpret lower RMSE as proof of lower variance or conserved total light.
* The Studio importer also recognizes diffuse UV image graphs with RGB
  curves, POINT/TEXTURE mapping and Object Info Random threshold switches.
  It uses the instance ID as a random proxy. Vertex paint overlays and
  image-driven bump are baked as described below. The sampled desk surfaces use
  diffuse closures, so no extra specular coat was added.

### Projected window selection and Blender diffuse/glossy mixtures

Use the fresh export and Resident settings below. The 512 spp Classroom
images use the same frame, view and independent 1024 spp linear reference
as a962b3f. GPU times exclude scene conversion, startup, saving and OIDN.
The original and new sessions were separate, so timings are descriptive.

* Estimate window selection probability from the hemisphere-clipped
  projected solid angle divided by pi, capped at .375. The window can
  contribute when its center is below the surface horizon. Actual
  visibility is still traced. Use the same mixture PDF for both branches.
  Secondary diffuse vertices give the sun a bonus of one quarter of its
  positive incidence cosine while retaining a uniform component. These
  are proposal heuristics. Clipping can change their expected result.
  Related reading: [portal-masked environment sampling](https://www.benedikt-bitterli.me/pmems.html).
  No external code was imported.
* Preserve constant Mix Shader probabilities for image-based Lambert
  diffuse and neutral constant isotropic glossy. Use the existing GGX
  sampler with constant glossy color instead of the varnish tint and
  view-dependent metal Fresnel. The props tile stores perceptual roughness
  and glossy probability. Extra R/G = 1/0 with B in [.025,.325] is outside
  the normal disk and encodes neutral gloss. Re-export and use matching
  quality shaders. Texture quantization, normal inputs on these closures,
  multiscatter compensation and missing roughness maps limit equivalence.
  The floor uses a .02 glossy fraction. Student desks use diffuse shading
  in the original file. There are no per-scene tint or exposure overrides.

|512 spp|GPU s|Linear RMSE|8-bit MAE raw / CUDA OIDN|Ceiling Y|Desk Y|Window Y|
|---|---|---|---|---|---|---|
|Cycles OptiX|not isolated|.01689|2.907 / 2.135|.13597|.11637|.75638|
|DXR|3.636|.137190|13.839 / 13.757|.10041|.13085|.59509|
|Vulkan|3.826|.137203|13.846 / 13.765|.10036|.13071|.59506|

Repeat GPU times 3.628 / 3.848 seconds. The floor mixture alone gave
.137058 / .137072 RMSE. Doubling the projected probability with a .625
cap worsened it to .139998 / .140013. Halving the projected probability
and doubling the solar bonus gave .138790 DXR despite brighter windows.
The retained combination improves window mean Y over both previous
backends. Ceiling Y improved slightly on DXR but regressed on Vulkan.
At 48 spp, direct / indirect Y were .128086 / .052264 DXR and
.128035 / .052251 Vulkan. The low ceiling is not explained by global
indirect energy alone. LED issue updates 52/32 concern separate
radiometry experiments. No change to sub1 revision 0015556 was used.

Run python tests/studio_glass_slab.py with both Studio builds for a
separate near-normal 3-degree FOV air / 2.5 / air slab, black environment
and unit emitter. 256 square, 64 spp, no absorption or interference.
For R=((n-1)/(n+1))^2, each additional internal round trip multiplies
the preceding term by R^2. Compare the finite sum starting at (1-R)^2
against measured RGB with .002 absolute tolerance for Monte Carlo and
finite angles. This verifies smooth interfaces only.

|Depth|Theory|DXR|Vulkan|
|---|---|---|---|
|3|.666389|.666450|.666450|
|5|.688870|.689017|.689017|
|7|.689629|.689781|unsupported by Studio Vulkan deep-walk validation|

### Blender diffuse limits and UV graphs

Use the guide command above on a fresh export. For the 512 spp test use
Ray Studio Resident.begin with depth 5 and batch 16, then draw the zero
orbit for 32 batches. The single-shot CLI still has its 64 spp limit.
The renderer gets no overrides based on material names, coordinates or scene.

* For eligible UV-only diffuse graphs rooted at Mix or Hue/Saturation,
  evaluate color as emission on a temporary unit plane in Blender Cycles.
  No scene lighting is baked. Store a 512-square linear map. This supports
  image mixing, UV noise, ramps and curves for the wall and ceiling.
  The result repeats over one tile. Non-periodic mappings beyond a unit
  tile, directional inputs, diffuse bump and texture derivatives remain
  limitations. The standalone glass atlas imports constant roughness and
  image-driven bump using a unit-chart approximation. Its tangent XY goes
  through the existing Studio glass normal path.
* Classroom's large window is a back-facing sky emitter with a transparent
  front, hidden from camera and shadow rays. It is not a glass pane. A
  different small window uses Glass BSDF with a bump texture. Preserve
  Fresnel reflection, TIR and successive interfaces. For guided scenes
  with a depth record use the existing correlated Smith transport path.
  No separate absorption volume or unlimited internal bounces are inferred.
  See [Walter et al.](https://www.cs.cornell.edu/~srm/publications/EGSR07-btdf.pdf).
  No external code was copied.
* Use the angular rectangle proposal at diffuse vertices including later
  bounces. Keep the two-bin sky fallback and evaluate the actual mixture
  density on both branches. When the eighth light has two free W slots,
  -1832 identifies the diffuse cap from Blender. Origin W tracks one plus
  diffuse depth. Spatial GI and receiver-guide variants reserve that lane
  and do not apply the cap. Only diffuse finish 0 increments the counter.
  Keep one terminal BSDF connection to emissive geometry. Rejecting that
  connection raised DXR RGB RMSE to .142753 and reduced window Y to .53724.
  Retaining it without angular guidance gave .138073 and .57596.
  Flat lamp picks on the UV-only variant raised desk Y to .14139 DXR.

Classroom frame 1, RTX 4070 Ti, DXR and Vulkan, 1920x1080, 512 spp,
Standard view, no exposure fit, raw float RGB against a separate seed 9173
Cycles 4.3 OptiX 1024 spp reference. Tree off, original clamp, no adaptive
Cycles sampling. Original Studio 3fe9dec and current results. OIDN is
2.5.1 CUDA HDR color only on the same linear buffers. One timing per
configuration from separate sessions, GPU only, excludes export, setup,
display and OIDN. No statistically established speed gain.

|API|GPU seconds|RGB RMSE|Display MAE /255|Mean Y|Ceiling Y|Desk Y|Window Y|
|---|---|---|---|---|---|---|---|
|Cycles 512|not timed separately|.01689|2.907|.22557|.13597|.11637|.75638|
|DXR before|4.479|.14176|16.207|.19649|.09126|.13002|.58308|
|DXR after|4.172|.13727|14.419|.20182|.09967|.12898|.58728|
|Vulkan before|4.681|.14174|16.026|.19921|.09319|.13377|.58338|
|Vulkan after|4.508|.13729|14.124|.20486|.10196|.13313|.58770|

Regions in pixels (x,y exclusive upper): ceiling [520,960) x [30,210),
desk [700,1410) x [550,970), window [1600,1920) x [0,540).
The UV and glass map change alone yielded .136972 / .137054 RMSE but
did not respect the diffuse limit. Prefer the authored limit in this study.
Post-OIDN display MAE changed from 16.129 to 14.337 and 15.949 to 14.044.
Separate 48 spp diagnostic layers vs the existing 512 spp Cycles passes:
direct Y .12030 to .12736 DXR and .12067 to .12772 Vulkan (Cycles .14875).
Indirect Y .05184 to .05046 DXR and .05417 to .05309 Vulkan (Cycles .05303).
DXR indirect agreement worsened. Light groups, sampling and bounce
semantics are not identical. No separate validation of internal glass
paths in isolation. Issue 52 concerns sky calibration, sub1 0015556
checks quadrature and sphere predicates, neither imported here.

### Shadowless rectangle ablation (supersedes the projected guide below)

Reproduce with Blender 4.3 bpy Python and a second Python with OpenEXR and numpy.
Use an expendable output file. The script does not save the blend.

```
python experiments/renderer-performance/cycles_area_probe.py main.blend scratch.exr exterior_fillLight /path/to/exr-python
```

Classroom, RTX 4070 Ti, 1920x1080, OptiX 32 spp, 5 bounces, no adaptive
sampling or denoising. Mean linear Y over the entire target light group,
including indirect paths. Each row independently starts from the original
light with tree off, shadow off, MIS off, direct/indirect limits 5.5/3.
The sensitivity runs are separate from the existing 512 spp image reference.

|Change|Target Y|Whole image Y|
|---|---:|---:|
|None|.000391135|.225689|
|Rotate 180 degrees about local X|.236938|.462235|
|Enable shadows|.000391135|.225689|
|Enable lamp MIS|.00511408|.230396|
|Enable tree|.00342483|.255760|
|Half power|.000391131|.225689|
|Remove limits|.06268588|.325328|
|Half power without limits|.03134294|.293985|

The cross product of exported edges points along local -Z, approximately
(.73058, 0, .68283). Reversing it raises positive coverage from .155%
to 96.0%. Keep the original. At full spread the red radiance is
1963.49536 / (pi * .75 * 8.3) = 100.402 in the exporter convention.
The matching unclipped response to halving power checks linearity, not
absolute calibration. Shadow suppression does not imply two-sided emission.
[Cycles NEE](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/integrator/shade_surface.h#L338-L344)
uses the PDF and MIS weight before accumulation. Toggling lamp MIS changes
path eligibility too. These finite-sample differences do not establish an
unbiased MIS error. No MIS toggle or compensating gain was forced.

For primary receivers on the emitting side of a dominant shadowless panel,
omit the additional center-based selection bonus. This restores the flat
conditional lamp proposal there without dropping support. Elsewhere retain
the old proposal to avoid changing the clipped response of other lights.
For diffuse shadow-casting rectangles reuse the existing solid-angle inverse
map in place of repeated polygon integrations. Small, skewed, grazing or
degenerate cases fall back to uniform area. Route 17 remains independent.
See [Urena et al.](https://www.ugr.es/~curena/publ/2013-egsr/).
No external implementation was imported.

Studio 48 spp depth 5 with the window guide. The old lamp 10 values below
become .057706 / .00037455 DXR and .057524 / .00037447 Vulkan. Thus
clipping removes about 99.35% versus Cycles 99.38%. The remaining relative
difference in clipped energy is about -4.3% instead of +72%. The unclipped
estimate is still low and very sparse. The full image direct Y is .120303 /
.120672. No claim of recovered physical power or full direct-light parity.

Against the same 512 spp Cycles image, linear RGB RMSE .145036 to .143846
DXR, .145012 to .143846 Vulkan. Display MAE in 8-bit levels 17.591 to
17.484 and 17.298 to 17.199. Window upper signed P99 .34933 to .33643
DXR, but whole-image absolute Y P99.9 rose slightly from 1.23206 to 1.23237.
Solid angle alone gave .144035 / .144034 RMSE. Four paired runs against
a77f312, alternating order, no dropped runs, GPU dispatch/workload ms
excluding startup and saving. Median DXR 472.165 to 485.619, Vulkan
504.267 to 516.625. Keep the guide optional.

The final variant additionally rejects back-facing rectangles in the
single-draw daylight loop. For normal N = U cross V, N dot (C + uU + vV - P)
is independent of u,v in exact arithmetic. A small dead band around zero
avoids some near-plane cases but is not a floating-point error proof.
The full-HD beauty PFM files matched the preceding variant byte for byte
on each API. Lamp-layer diagnostics above preceded the early out.
The independent FP64 quadrature test checks solid angle and moments, not
shader rounding. A second AB/BA series vs the same original follows.

|API|Original ms|Final ms|Median original / final ms|
|---|---|---|---|
|DXR|613.679 469.247 503.062 473.481|480.122 501.814 451.175 484.019|488.272 / 482.071|
|Vulkan|533.107 472.161 534.071 535.295|538.591 530.701 509.377 503.044|533.589 / 520.039|

Each API won only two pairs. The small median reductions are within the
observed variation. Do not enable the guide globally based on these timings.
The updated lighting research issue 52 concerns monthly sky transfer, not
this panel. No new sub1 main revision beyond a2a0546 was seen.

### Projected rectangles and first-draw telemetry

The previous opt-in window guide used the existing clipped spherical polygon
integrator on both APIs for diffuse receivers of shadow-casting rectangles.
It approximates projected solid angle by a piecewise uniform distribution.
An aspect ratio of at least 4 uses two cuts on the longer axis (three polygon
integrals instead of five), otherwise four alternating cuts. Multiply the
actual child probabilities, including their floors, by four or sixteen.
The explicit route 17 study keeps its original grid. The solid-angle build
does not compose two warps. Shadowless lamps keep the area proposal.
For the primary dominant area bonus evaluate the capped direction density
of the existing BRDF sampler at the center, using cosine for diffuse.
The bonus ranges from 3/32 to 11/32. All lamps retain uniform support.
This is a center proxy, not exact product sampling or an LTC implementation.
See [Peters 2021](https://momentsingraphics.de/Siggraph2021.html).
No external code was imported.

Run on the same Classroom export and hardware as below. Reproduce with
the guide command above, and for diagnostic inputs use:

```
python experiments/renderer-performance/studio_lamp_energy.py scene.rt
python experiments/renderer-performance/cycles_tree_probe.py scene.blend probe.exr
python experiments/renderer-performance/blender_reference.py scene.blend tree.exr --samples 512 --depth 3 --passes --light-tree
```

The Studio script expects a writable scene directory and a WFL clamp
header. Light-layer alpha lanes 4–6 accumulate eligible primary draws,
bonus mass and dominant selections before visibility. Predicted vs observed
for lamp 10: DXR .284479 vs .284581 and Vulkan .284478 vs .284564.
All other lamps have probability .079502 each averaged over those draws.
This is a PMF check, not a measurement of incident radiance.

Cycles 4.3 has Light Tree **off** in this blend. Its [flat distribution](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/scene/light.cpp#L388-L410)
gives equal mass to explicit lights conditional on that family.
[Tree selection](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/light/tree.h)
depends on the shading point. The standard passes did not expose its raw
per-hit PMF. The one-sample zero-bounce probe measures the fraction of pixels
with any positive RGB in each Combined_Probe group. It includes occlusion
and BRDF rejection and groups repeated instances. These are not raw picks
or mutually exclusive events. Group IDs follow printed object order.

|Group|Tree off %|Tree on %|
|---|---:|---:|
|Sun|.610|3.519|
|Hall|.089|.110|
|Six ceiling instances|19.480|6.819|
|Board|1.346|1.445|
|Exterior fill|.0069|.0585|

With source clamps, 512 spp Cycles tree off/on direct mean Y .148749 /
.161855, indirect .053033 / .070053, beauty .225445 / .255570. Keep the
off film as the original reference. Different distributions interact with
sample clamps. Tree-on RGB RMSE improved .217602 to .216767 DXR and
.217501 to .216741 Vulkan.

48 spp, depth 5, RTX 4070 Ti, Windows Release, 1920x1080. Linear light
layer Y before / after **both** sample limits, separate renders with
identical seeds. These layers include indirect paths. Changes to subsequent
path decisions and finite sampling mean the difference is not an exact
per-event histogram.

|Lamp|DXR|Vulkan|
|---|---|---|
|1|0.0663648 / 0.0465351|0.0680629 / 0.0467010|
|2|0.0030306 / 0.0022883|0.0031057 / 0.0023341|
|3|0.0020326 / 0.0020325|0.0020957 / 0.0020954|
|4|0.0015194 / 0.0015193|0.0016066 / 0.0016062|
|5|0.0028661 / 0.0028660|0.0029867 / 0.0029857|
|6|0.0029337 / 0.0029347|0.0030118 / 0.0030122|
|7|0.0033550 / 0.0033553|0.0034292 / 0.0034284|
|8|0.0035982 / 0.0035981|0.0037684 / 0.0037642|
|9|0.0067895 / 0.0053000|0.0081598 / 0.0063039|
|10|0.0614484 / 0.0006725|0.0612666 / 0.0006724|

Direct mean Y increased .118577 to .120152 DXR and .119156 to .120552
Vulkan. The deficit remains 19.22% / 18.96%. Projecting all lamps raised
window upper signed error P99 to .761 DXR. Sun-only BRDF preference raised
desk RMSE to .126, so neither was retained. Window P99 .36430 to .34933,
desk RMSE .08172 to .08365 DXR for the selected combination.

Four interleaved pairs AB BA AB BA versus 8494033, with identical bounded
load polling and no dropped runs. GPU ms only, no setup, saving or admission.
One old DXR launch exceeded the quiet wait. No established speed gain.
The change stays behind the optional daylight guide. Light layer telemetry
is absent from timed beauty shaders.

|API|Old ms|New ms|Tree-off RGB RMSE old / new|
|---|---|---|---|
|DXR|497.110 383.101 502.847 428.766|508.361 505.834 391.591 421.773|.146334 / .145036|
|Vulkan|548.685 546.350 503.909 526.939|548.602 638.679 538.443 499.938|.146184 / .145012|

### Sky luminance split and energy accounting

Re-export with --studio-window-guide. For the largest eligible opening
and at least seven lamps, project the linear sky probe onto the emitting
hemisphere of its first triangle. Integrate luminance times solid angle
and projected cosine on either side of one tangent axis. Save the positive
fraction (bounded to 1/8 through 7/8) in lamp seven's spare V.w. Missing
data defaults to equal weights. Reweight both bins by their actual widths
on the clipped rectangle before selecting a point. Both cosine and portal
draws evaluate the same mixture. This two-bin proposal is a low-order
experiment inspired by [portal sampling](https://www.benedikt-bitterli.me/pmems.html),
not a full rectified environment map. It misses narrow peaks and assumes
consistent winding. No external code was imported. Classroom fraction
0.520423, so little change is expected here.

For a Studio export with three or more lamps, opaque camera hits on
emission use three spare lamp alpha lanes. Include unlit sky hits after
two or more scatterings in indirect emission, previously omitted. The
new transport_direct and camera_emission are diagnostic subsets. Never
add them on top of a Light Mix. Direct includes the remaining residual.
This partition assumes no untracked environment or medium contribution.
Closure checks the arithmetic, not the path classification in isolation.

```
python experiments/renderer-performance/blender_reference.py scene.blend passes.exr --passes --samples 512 --depth 3
python experiments/renderer-performance/studio_energy.py passes.exr scene.rt --spp 48 --depth 5
```

Classroom 1920x1080, RTX 4070 Ti, Blender 4.3 OptiX, no denoise. Cycles
direct and indirect sum diffuse, glossy and transmission times their
respective colors. Compare linear mean Rec.709 Y before display. Integrator
depth settings differ and these are not identical BSDFs or sample budgets.

|Film|Camera + environment|Direct|Indirect|Beauty|
|---|---:|---:|---:|---:|
|Cycles|.023663|.148749|.053033|.225445|
|DXR|.023630|.118577|.051752|.193959|
|Vulkan|.023621|.119156|.054082|.196860|

Closure RGB MAE below 6e-8. On the old export, corrected DXR indirect
includes .027941 emission in addition to .023834 explicit bounced lamps.
Turning off only the direct clamp (second lamp U.w from -16.5 to 0 on
a diagnostic copy) raised direct Y to .195645 / .196267, while indirect
was .051733 / .054062. This isolates a large sensitivity to clamping,
not a unique explanation for the different direct sample distributions.
The source limits remain in place. A long-axis area proposal trial raised
DXR window signed P99 to .648 and was rejected.

Four interleaved runs as below, against 5553943. Same preflight check.
Fresh .blend exports matched both pre-exported PFM files byte for byte.

|API|Old GPU ms|Sky split GPU ms|Linear RGB RMSE old / new|
|---|---|---|---|
|DXR|386.886 396.476 525.423 446.742|504.825 370.818 462.256 469.234|.146342 / .146334|
|Vulkan|477.762 463.731 568.123 554.958|407.857 433.186 560.540 502.456|.146190 / .146184|

An async lookahead request in the DXR trial did not activate on this
shader route. The shipped --dxr-flow option instead connects existing
fence-timed batch pacing. Four subsequent --gpu-quiet --dxr-flow runs
510.435 496.618 467.749 527.493 ms, population SD 21.88 vs 49.45 ms
unpaced, median 503.53 vs 465.75 ms. Identical PFMs. Different load
windows and sample size prevent a causal stability claim. Keep optional.
No single-backend speed guarantee. Issue 32 concerns spectral LED
metamers and is outside this RGB sky test.

### Local portal proposal and bounded GPU admission

On the primary diffuse bounce, intersect the window proposal with a
square of half-width twice the perpendicular distance around the receiver
projection. Use its clipped area and support in both branches of the PDF.
The actual directional sky remains intact. The cosine branch retains at
least 62.5% probability. An empty rectangle falls back to cosine. Keep
the original scene sample clamps. No source exposure or emission changes.
A transparent portal now advances by the larger of 1e-6 and approximately
one relative float epsilon instead of 1e-5. A rear emitter 5e-6 behind
the portal survives the regression test. This offset is not a general
robustness guarantee for coincident faces or large world coordinates.
Studio analytic draws have zero projected competing density and now
skip that BSDF PDF evaluation. Non-Studio MIS remains unchanged.

Use --gpu-quiet for optional launch admission. Two readings below 45%
or approximately three seconds of polling, fail open on unavailable
telemetry. This is a host wait before launch, not GPU preemption. Include
it in end-to-end measurements. The A/B harness polled nvidia-smi before
both executables with these limits and a 200 ms interval. The CLI uses
the existing Studio scheduler with backoff. The last old Vulkan run
timed out at 91% utilization and is included. Wait range 285–3020 ms.

Classroom export, RTX 4070 Ti, same 48 spp settings and 512 spp Cycles
reference as below. AB BA AB BA against e883e40. No runs removed.

|API|Old GPU ms|New GPU ms|linear RGB RMSE|window signed Y P99|
|---|---|---|---|---|
|DXR|438.957 506.549 493.426 505.052|414.582 391.982 500.074 342.579|.147276 to .146342|.37402 to .36475|
|Vulkan|455.958 528.318 537.508 420.444|424.146 478.673 519.172 395.320|.147129 to .146190|.37416 to .36498|

GPU population SD 27.63 to 56.97 ms DXR and 49.10 to 47.93 ms Vulkan.
Four pairs do not establish a stable speedup or isolate admission cost.
Window RMSE .34636 to .34406 and .34627 to .34396. Mean Y .193993
and .196892 remains below .22544. Explicit bounced lamp AOV Y .024134
to .023834 and .025729 to .025448. Remainder includes unlit emission
and cannot isolate all GI. Increasing bounce-one solar mass to 3/32
raised mean Y to .194832 and .197818 but worsened window signed P99
to .39309 and .39347. Extending the previous guide to all bounces
worsened full RGB RMSE to .147596 and .147446. Neither was retained.
Issue 52's moving-sun reuse proposal requires a time series and is
not evaluated by this static test.

### Receiver orientation and the cost of clamping

Same export and settings as below, comparing bdc0127 and the new shader.
The area bonus is 1/8 + max(0, cos(receiver, center direction))/4,
capped at 3/8. The uniform path retains support and the reciprocal uses
the sum of probabilities. This one-center approximation does not implement
[adaptive tree splitting](https://fpsunflower.github.io/ckulla/data/many-lights-hpg2018.pdf).
Skip candidate scoring for a single draw. Vulkan's clear-shadow shader
now shares one fourth-quadrant atlas lookup across skin and non-skin
lanes. This does not halve per-pixel fetches. No isolated stage timing.

|API|GPU ms old / new in run order|linear RGB RMSE|window signed Y P99|window Y RMSE|
|---|---|---|---|---|
|DXR|393.984 889.823 719.090 / 410.329 403.363 920.871|.147239 to .147276|.42248 to .37402|.34794 to .34636|
|Vulkan|531.393 936.823 917.413 / 470.354 433.829 1053.799|.147091 to .147129|.42340 to .37416|.34782 to .34627|

AB BA AB with large external load shifts. DXR lost two pairs, Vulkan
lost one. Do not infer speedups from these medians. Display RGB8 RMSE
fell from 24.912 to 24.906 and 24.722 to 24.712 respectively. Global
P99.9 absolute Y error rose from 1.237 to 1.245. Keep the daylight
guide experimental. Doubling the portal cap and scale with combined
sun/area bonuses gave .15255 DXR linear RMSE. Raising primary area
bonus alone to .5 gave .14907. Neither was retained.

Explicit bounced lamp AOV mean Y .023874 to .024134 and .025446 to
.025729, largely offset by direct Y .046110 to .045603 and .046499
to .045972. Beauty .193905 / .196803 vs .22544 reference. The window
accounts for 42.85% / 47.10% of the signed full-frame deficit. These
are spatial shares, not independent causal fractions.

Diagnostic only: set the indirect clamp W in the second lamp's third
float4 from -9 to zero on a copy of the export. Mean Y rose to .203899
/ .208832, but peak Y went from 2.56 to 32.72 / 20.68 and window Y
RMSE to .4440 on both. This isolates a loss mechanism, not the cause
of the entire difference from Cycles, which also clamps. For fixed
nonnegative contribution x, selection probability p and cap C, the
expected clipped contribution is min(x,pC). Changing proposals can
therefore change the mean. Keep the source clamps.

### Painted surfaces and indirect daylight

Re-export the scene with the command above. For subsequent ordinary
lamp draws, assign 1/16 at bounce one and 1/8 thereafter to the strongest sun (RGB sum) and the rest
uniformly, or use uniform sampling without a sun hint (including six
lamps). The seventh lamp carries the optional one-based hint. This is
an empirical sampling choice, not an energy multiplier. Emission seen
after one scattering event now uses the direct clamp, in agreement
with [Cycles light passes](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/film/light_passes.h).
Explicit next-event samples still use the current bounce.

For supported diffuse curves, interpolate POINT or CORNER colors at
texel centers before applying a constant-factor Overlay. A Bump fed by
the same image's Color with constant strength and distance uses wrapped
central differences and a triangle surface metric, including UV skew.
See [surface gradients](https://jcgt.org/published/0009/03/04/) for
related background. Constant Height contributes no slope even when
Strength is mapped. This covers the student desks' paint and the teacher
desk's height input. Baking costs export time and additional maps.
Overlapping UV islands use the last face. Degenerate UVs and bounds
over four map areas are skipped. This does not evaluate arbitrary graphs.

RTX 4070 Ti, Windows Release, pre-exported Classroom, 1920x1080,
48 spp depth 5, no denoising versus Blender 4.3 Cycles OptiX 512 spp.
AB, BA, AB against 236c5e3. Times exclude import, startup and saving.

|API|GPU ms before / after, in run order|linear RGB RMSE|window Y RMSE|desk Y RMSE|
|---|---|---|---|---|
|DXR|468.339 483.882 450.386 / 448.645 451.022 457.564|.15654 to .14724|.38029 to .34794|.08427 to .08182|
|Vulkan|496.892 492.241 463.130 / 488.934 514.830 521.763|.15639 to .14709|.38019 to .34782|.08586 to .08347|

Top-left origin, half-open window x=1600:1920 y=0:540 and desk
x=700:1410 y=550:970. DXR window signed Y error P99 rose from .298
to .422 despite lower RMSE. Mean Y remains below .22544 (.19389 DXR,
.19678 Vulkan). Separate light-layer captures show explicit bounced
lamp Y .01868 to .02387 and .01980 to .02545 respectively. These
exclude mesh emission and are not the entire indirect pass. Do not
compare individual samples between layer and beauty kernels.

The Vulkan median regressed 4.6%. An alternative selecting one hint
address before loading lost all three Vulkan pairs under higher load.
Secondary sun mass .25 increased DXR RMSE to .15289. Keep the guide
opt-in, with no claim of general acceleration. Run tests/studio_daylight.py,
tests/studio_vertex_bump.py (bpy), and tests/studio_lamp_identity.py.

### Classroom measurements

Windows Release, RTX 4070 Ti, 1920×1080, 48 spp, depth 5, no denoiser.
Reference was the original Blender 4.3 Cycles OptiX 512 spp film with scene
clamps. Previous shaders and export from 3a7860f versus curves + guide.
Alternating order AB, BA, AB. Pre-exported inputs, GPU times exclude
startup, conversion and saving. All paired linear films matched the
corresponding direct Blender-import film exactly on each API.

| Metric | DXR previous → new | Vulkan previous → new |
|---|---:|---:|
| GPU ms median | 695.08 → 664.90 | 774.56 → 723.38 |
| Linear RGB RMSE | .186667 → .156540 | .186160 → .156393 |
| Display MAE, 8 bit | 20.84 → 18.62 | 20.43 → 18.24 |
| Desk Y RMSE | .16321 → .08427 | .16452 → .08586 |
| Desk mean Y, ref .11634 | .18561 → .12892 | .18793 → .13216 |
| Full mean Y, ref .22544 | .22242 → .18328 | .22624 → .18573 |
| Upper-right window Y RMSE | .37122 → .38029 | .37120 → .38019 |
| P99.9 absolute Y error | 1.036 → 1.266 | 1.036 → 1.266 |

Desk region x=[700,1410), y=[550,970), window x=[1600,1920), y=[0,540).
These are evaluation crops only. DXR GPU dispatch times were 695.077,
691.440, 725.959 vs 664.895, 657.630, 711.073 ms. Vulkan workloads were
766.016, 774.559, 790.655 vs 718.533, 723.383, 756.605 ms. This is a
same-session gain under load, not a stable interactive frame time.

Curves alone with the previous shaders gave .17862 / .17793 linear RMSE.
An intermediate uniform lamp proposal plus window guide gave .15814 /
.15800. A separate 512 spp Cycles render with sun power zero changed desk
mean Y by .04940. Zeroing just the sun RGB in the new WFL changed it by
.07454 / .07130. This includes indirect effects, not just direct sun.
Excess sun and insufficient fill remain. Leave the guide optional.

Run tests/studio_daylight.py for independent numerical density checks.
The source check still showed project issue 138 and sub-research issue 22,
head a2a05462. No source ledger advance for unreviewed work.

## Follow-up: directional window visibility and contribution limits

The following supersedes the original hit-only window behavior described
below. Repeat the command in the original experiment with either backend.
With both lighting switches enabled and at least two supported lights, the
export now imports Cycles sample limits. Use --no-studio-sample-clamp for
an unclipped diagnostic or --studio-sample-clamp to request it explicitly.
Re-export old .rt inputs to capture object visibility and the new WFL fields.

The supported Backfacing mix uses a pure white transparent front and a sky
back. Front hits continue the ray without a BSDF bounce (up to eight skips).
The exporter separates shared materials by object camera/shadow flags.
Negative unlit IOR codes -1 through -4 encode normal, camera-hidden,
shadow-hidden and both hidden, respectively. Shadow traversal in the native
clear-shadow kernels rejects transparent portal candidates without accepting
the entire shadow segment. No material or object name from Classroom is used.
This is not a full dielectric pane simulation. General tinted transparent
mixes and all Cycles ray visibility categories are not supported.

The W values of light two's U and V store negative three times the direct
and indirect settings. Zero disables a limit. The -1705 guide marker is
reserved. Direct-light and emission contributions in the tested Studio
path are limited by their RGB absolute sum before sample averaging. This
is a biased reproduction option, not a final image filter. Separate
experimental glass MIS, replay and adaptive routes are not validated.
Point and sun scoring avoid fetching the two area axes in the linear loop.

Classroom, same 48 spp, depth 5, 1920×1080, RTX 4070 Ti, ten lamps, stock
Release, Cycles 512 spp reference with original clamps. Recompiled the old
wave shader from 2ee0d3d and alternated old/new, new/old, old/new using
the updated host and corresponding old/new exports. All 12 films exactly
matched their respective baseline or direct Blender-import result on the
same API. Measurements exclude startup and file I/O.

| Metric | DXR previous → new | Vulkan previous → new |
|---|---:|---:|
| Linear RGB RMSE | .398831 → .186667 | .398887 → .186160 |
| Display MAE (8 bit) | 24.83 → 20.84 | 23.60 → 20.43 |
| Mean Y (Cycles .225445) | .189728 → .222421 | .193204 → .226241 |
| Peak Y (Cycles 2.98) | 33.47 → 2.70 | 33.47 → 2.70 |
| P95 absolute Y error | .34469 → .41822 | .34578 → .41311 |
| P99.9 absolute Y error | 4.368 → 1.036 | 4.369 → 1.036 |
| Upper-right 320×540 Y RMSE | 1.049 → .371 | 1.049 → .371 |
| GPU ms median | 672.32 → 670.94 | 701.64 → 750.28 |

DXR samples in ms were 345.105, 672.317, 676.030 versus 356.183, 697.351,
670.942. Vulkan recorded 441.340, 701.644, 742.332 versus 413.007,
750.285, 750.819. The load changed sharply after the first pair. A separate
new-only series gave 397.44 / 389.65 ms medians. No reliable speed gain.
An additional attempt to bypass zero-factor MIS evaluation and shadow queue
writes gave 744 / 812 ms in one loaded run and was reverted.

Visibility alone against the clamped reference gave RGB RMSE 1.645 on
both APIs. Limiting only hit emission before fixing visibility still left
peak Y above 33. The combined change reduces outliers but sunlight on
desks remains too strong. Do not infer unbiased transport from mean Y.

Related reading: [portal-masked environment sampling](https://www.benedikt-bitterli.me/pmems.html)
addresses proposal efficiency and is not implemented here. Consulted
[Cycles settings](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/scene/integrator.cpp)
and [light passes](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/film/light_passes.h)
for the meaning of the input values. No external code was imported.

## Original experiment

The two import switches work independently with DXR and Vulkan. For example,

```
python tools/render.py scene.blend result.png --backend vulkan --size 1920 1080 --depth 5 --spp 48 --studio-analytic-lights --studio-emissive-surfaces
```

* Analytic lights include point, rectangular area and sun sources. Constant
  emission, constant-temperature blackbody, quadratic falloff and disabled
  shadow casting are supported. Disk and ellipse area lights still use the
  rectangle approximation. Unsupported light graphs are reported and skipped.
* WFL type 2 stores the direction towards the sun and the sine of its angular
  radius. Add 4 to bypass visibility. A finite sun with normal irradiance E
  has radiance E/(π sin²(radius)). Sample its projected cap and divide E by
  the sampled cosine. Radius zero uses the delta limit. Smooth falloff is in
  the unused point U.x or negated area flux.w. Extended source types use
  linear selection because finite tree bounds cannot represent a sun.
* Surface emission supports constant emission and the backface-gated
  Transparent/Emission graph with Reflection → Hosek sky → RGB curves →
  Hue/Saturation. A 512×256 directional probe is normalized per channel
  before texture upload. This is hit-only emission. The surface does not
  reproduce front-side transmission, and there is no mesh light NEE here.
  The procedural graph is a subset, and blackbody RGB uses approximate CMFs.
* Only exporter-reserved mapStudio followed by a decimal ID enables the
  four-tile diffuse atlas. A white multiplier alone previously turned ordinary
  color images into emissive materials. skyStudio with a decimal ID marks
  directional unlit maps. Neither flag requires a larger GPU record. A scene
  without hair can now use the same native Studio kernels and AOVs.

## Measurements

RTX 4070 Ti, Windows Release, 1920×1080, no denoising. GPU times in ms are
DXR gpu_dispatch_ms and Vulkan workload_ms, not application wall time or
resident viewport FPS. Three separate invocations per median. Linear RGB
RMSE and 8-bit display MAE against Blender 4.3 Cycles OptiX, frame 1, three
bounces, using the Blender view for both films. Quality is from the first
capture. These are scene reproduction errors, not pure variance estimates.

Classroom, 48 spp at depth 5 against 512 spp. Each pair is DXR / Vulkan.

| Import and shading | Linear RMSE | Display MAE | GPU ms |
|---|---:|---:|---:|
| Old interpretation, 2 lights | .64126 / .64129 | 86.28 / 85.47 | 290.17 / 316.17 |
| Explicit atlas, 10 lights | .43072 / .43046 | 67.64 / 66.04 | 439.20 / 515.96 |
| Also surface emission | .39846 / .39851 | 24.97 / 23.73 | 486.60 / 518.86 |

Mean linear Y with emission was .18910 / .19252 versus .22544. Window
light and paper improved, but desk reflections, depth of field and noise
still differ. The added light transport costs time. No exposure fitting.
Separately, the command above with stock shaders and direct Blender import
gave .39883 / .39889 RMSE, 24.83 / 23.60 display MAE and 384.68 / 523.53 ms
in a single run. The table uses pre-exported geometry with transmission,
not the stock command.

With the **same stock shaders and atlas fix** in both arms, switching
both importer options together produced the following results on the
pre-exported Classroom inputs (OFF/ON, ON/OFF, OFF/ON). OFF retains the
two legacy lights. ON includes seven points, two area lights, one sun
and hit-only emitters. This is a fidelity change, not a speed optimization.

| API | GPU median ms OFF → ON | Linear RMSE OFF → ON | Display MAE OFF → ON |
|---|---:|---:|---:|
| DXR | 252.36 → 441.30 | .431269 → .398831 | 100.36 → 24.83 |
| Vulkan | 275.57 → 466.86 | .431252 → .398887 | 100.23 → 23.60 |

All 12 RGB films were finite. For each API and setting the maximum absolute
linear difference across repeats was zero. Direct .blend import with both
options also reproduced the corresponding ON film exactly on each API.
This check does not imply equality across APIs or with Cycles.

The tail got worse. Using linear Y = .2126 R + .7152 G + .0722 B, P95
absolute error dropped from .944 to .345 / .346, but P99.9 increased
from 2.46 to 4.37. All 2074 largest absolute errors were positive in
each ON film. About 83% were in the top half of the rightmost sixth
of the frame. This 0.1% accounted for about 21.5% of squared Y error.
Classroom stores Cycles direct/indirect sample clamps 5.5/3 and glossy
filter 1.2. Junkshop stores 0/0 and 0.5. The reference script does not
explicitly override sample clamps. A separate 512 spp OptiX diagnostic with both clamps disabled
and the same frame, depth and resolution raised Cycles mean Y from .22544
to .32581 and peak Y from 2.98 to 62.97. Against that alternate reference,
stock ON linear RGB RMSE was 1.55202 / 1.55204 and P99.9 absolute Y error
was 33.37 / 33.35. The original scores above are unchanged. The source
clamps materially affect this comparison, but disabling them does not
resolve the transport mismatch. Portal visibility remains unisolated.
No final-film clamp was applied to force agreement.

## Optional solid-angle sampling

Set RT_STUDIO_SOLID_RECT=ON at configure time. For a front-facing rectangle
integrate z/(x²+y²+z²)^(3/2) in the emitter frame and invert the marginal
and conditional CDFs. This removes the varying geometry factor from the
weight. Distant, grazing, skewed and very small solid angles fall back to
area sampling. The projected-quad route and separate glass MIS pair retain
their own proposals. See [Ureña et al., 2013](https://blogs.autodesk.com/media-and-entertainment/wp-content/uploads/sites/162/egsr2013_spherical_rectangle.pdf).

Junkshop, 17 sources, depth 5, 2048 spp reference. Uniform → solid angle.

| API | spp | Linear RMSE | GPU ms |
|---|---:|---:|---:|
| DXR | 4 | .052440 → .050331 | 41.98 → 43.76 |
| Vulkan | 4 | .052459 → .050334 | 49.50 → 54.21 |
| DXR | 12 | .046369 → .045780 | 118.91 → 116.46 |
| Vulkan | 12 | .046371 → .045791 | 137.43 → 136.56 |
| DXR | 64 | .032810 → .032451 | 572.48 → 565.50 |
| Vulkan | 64 | .032829 → .032455 | 648.88 → 645.56 |

The Vulkan 4 spp solid-angle runs include 116.08 ms with possible concurrent
GPU work. No samples were removed. Gains at higher spp are too small for a
speed claim. Keep this off by default. These runs preceded the sky changes.
A 4 spp recheck with the new import logic gave identical Vulkan films and
DXR linear mean absolute differences below 8e-9 against the respective runs.

Both study tables used the experimental Wavefront defines WF_TERMINAL_EMISSION,
WF_RECEIVER_GUIDE=3, WF_REFLECT_CLEAR, WF_CYCLES_GLASS, WF_STUDIO_TRANSMISSION,
WF_GLASS_NEE, WF_GLASS_MIS, WF_GLASS_PATH_TYPE, WF_CORRELATED_OPAQUE and
WF_LOBE_IMPORTANCE. WF_COST0/1 were 656/348 and 691/361 respectively, with
WF_TERMINAL_SELECT=2 on Vulkan. Junkshop used oriented64 and auto fiber shadows.

Run tests/studio_solid_rect.py for FP64 quadrature and inverse checks,
tests/wave_studio_tree.cpp for tree coverage, and tests/studio_lamp_identity.py
for GPU checks. Pass --full-hd to repeat the layer identity cases at 1080p.
The numerical test is not a proof of shader floating-point behavior.

At the study boundary the newest local-project issue was #138 and the
sub-research issue was #22. The sub-research head a2a05462 did not move
during these trials. Its changes since the source ledger entry were not
evaluated here, so the ledger has not been advanced.

## Classroom fixture visibility and depth sensitivity

RTX 4070 Ti, Release resident Studio wavefront, 1920x1080, depth 5,
16 spp per batch, window guide, analytic lights and emissive surfaces.
Blender 4.3 OptiX reference, light tree off, Standard, no look or curves.
For 128 spp runs vary only cycles.diffuse_bounces or the Studio WFL
diffuse limit (the field after the -1832 marker in the next vec4's W).
Columns are mean scene-linear Y at cumulative limits 0 / 1 / 2.
Coordinates are half-open, origin upper left. These are sensitivity tests,
not exact path AOVs. Shadow and emissive connections remain at limit 0.

| Region x,y | Cycles | DXR | Vulkan |
|---|---|---|---|
| Ceiling 520–960,30–210 | .099538/.130098/.135866 | .102205/.137956/.147643 | .101951/.137675/.147358 |
| Desks 700–1410,550–970 | .099179/.112764/.116440 | .123995/.142335/.149940 | .124055/.142258/.149780 |
| Window 1600–1920,0–540 | .500472/.692487/.756863 | .388280/.570804/.624239 | .388072/.570575/.623988 |

Before this change the ceiling was .064726/.092394/.100412 on DXR.
At limit 0, disabling all explicit lamps then enabling just point lights
gave .044415 to .100960 on Cycles and .039780 to .064682 on DXR.
Disabling the Studio clamp did not recover this difference. Disabling
all point shadows gave .107560 but is physically inappropriate.
Two fixture meshes had Blender shadow visibility off. Preserve this for
constant emitters and diffuse fallback meshes independently of camera
visibility. The fallback still lacks the original metal shader. Other
material families need separate visibility support. Do not make all
blinds transparent. The source slats use opaque Diffuse and transmit
through gaps. No new slat BSDF was validated.

Disabling just the ceiling bump in Cycles raised Y from .135866 to
.138956. Studio now bakes shared UV color/height graphs into its tangent
atlas. Overlap and UV wrapping limit accuracy. A radiance-weighted aperture
proposal now also participates with solid-angle sampling. The two-bin
sky is a proposal, not a reconstruction of arbitrary exterior radiance.
The isolated pre-visibility variant had DXR ceiling .100395 at 512 spp.
Neither map detail nor proposal changes explain the old darkness.

The constant neutral MULTI_GGX mix uses a directional geometric series
in correlated Smith variants, inspired by the problem discussed by
[Heitz et al.](https://publikationen.bibliothek.kit.edu/en/1000058892).
It is not their full random walk or a measured wood model. No copied code.
The school desk uses Diffuse, and the floor uses ordinary GGX, so neither
was silently upgraded. The map regression explicitly checks both encodings
because new Blender glossy nodes default to MULTI_GGX.

| 512 spp raw | GPU ms | Linear RGB RMSE vs independent 1024 spp | Display MAE /255 |
|---|---:|---:|---:|
| DXR previous | 3636 | .137190 | 13.839 |
| DXR updated | 4189 | .139873 | 13.333 |
| Vulkan previous | 3826 | .137203 | 13.846 |
| Vulkan updated | 4426 | .139813 | 13.270 |
| Cycles saved reference | n/a | .016887 | 2.907 |

Cycles render plus write 23.651 s, not comparable to resident GPU times.
Single runs, no speed win. Retain authored visibility for semantic fidelity.
Display error fell but linear RMSE and desk brightness worsened. The ceiling
excess grows at deeper limits. Test secondary visibility and falloff next.
The separate near-normal IOR 2.5 slab at 64 spp now passes depth 7 on both
APIs (.689781 vs .689629). This does not validate rough glass at grazing.
Issue and source checks at the boundary found no new relevant change
(project #52/#32, sub1 #22 at 00155560). No source ledger advance.

## Conditional lamp clamping and daylight proposals

Classroom, same RTX 4070 Ti setup and regions as above. All images 512 spp.
Linear RGB RMSE and Standard display MAE use a separate 1024 spp Cycles
reference before denoising. Region means use linear Rec.709 Y. The saved
512 spp OptiX image uses depth 5, light tree off and the original scene
clamps. Its 23.65 s includes writing. OIDN previews are for inspection only.

| Method | Mean Y | Ceiling | Desks | Window | RMSE | MAE (8-bit) |
|---|---:|---:|---:|---:|---:|---:|
| Cycles | .225570 | .135966 | .116366 | .756382 | .016887 | 2.907 |
| DXR before | .234185 | .147669 | .149918 | .624454 | .139873 | 13.333 |
| DXR after | .224740 | .147433 | .127631 | .637528 | .138052 | 12.457 |
| Vulkan before | .233880 | .147364 | .149756 | .624205 | .139813 | 13.270 |
| Vulkan after | .224430 | .147125 | .127437 | .637282 | .138010 | 12.397 |

[Cycles flat distribution](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/scene/light.cpp#L430-L446)
reserves half the proposals for analytic lamps when mesh emitters participate.
For a homogeneous RGB magnitude cap C, p C(X/p,L) = C(X,pL).
Studio draws analytic lamps conditionally. Carry the class probability in
unused W lanes on the ninth light (-1833, .5) for a flat-light Blender
window export with a sky probe. Old files, shorter lists and occupied
lanes skip the new clamp rule. Apply it to the usual explicit lamp
estimator, including its light layers, independent of samples per batch.
Do not apply it to BSDF hits or infer it from brightness. This is an
approximation to Cycles because the probe is a proxy for mesh sampling
eligibility, conditional lamp PDFs differ and glass has separate MIS.
The estimator remains biased under clamping.

[Portal-masked environment sampling](https://www.benedikt-bitterli.me/pmems.html)
motivated comparing opening and cosine proposals. No external code imported.
Use a cheap projected-area estimate only for primary diffuse mixture
probability, evaluating the actual proposal density for both branches.
Secondary diffuse continuations use cosine sampling. For secondary
lamp draws, use a broader sun-facing proposal with a uniform tail.
The square root and mixture limits are heuristics, not physical constants.
No scene IDs, named materials, exposure changes or spatial corrections.

Uniform lamp selection in the 64 spp screen increased DXR desk Y to .1596.
A primary-only clamp variant with a weaker sun proposal gave desk .127690,
window .645489 and RMSE .139046 at 512 spp on DXR. Keeping it only at the
first vertex improved the window more but gave worse global error. These
variants change more than one parameter and cannot isolate individual costs.

128 spp cumulative diffuse limit 0/1/2 checks (same regions):

| Region | DXR | Vulkan |
|---|---|---|
| Ceiling | .102230/.137771/.147423 | .102007/.137494/.147118 |
| Desks | .101714/.120017/.127640 | .101756/.119919/.127452 |
| Window | .381392/.583248/.637326 | .381182/.583019/.637083 |

The desk increment from 0 to 2 was .025945 before and .025926 after
on DXR, versus .017261 in Cycles. The desk gain is overwhelmingly in
direct lighting. The secondary excess remains unresolved. The window
increment rose from .235959 to .255934 vs .256391 in Cycles. The window
still lacks direct energy. These cumulative differences are not pure AOVs.

Three consecutive resident 512 spp GPU totals (ms), same scene with
the new metadata ignored by the old shader. Release builds, 16 spp x 32.
DXR 4188.762 / 4070.023 / 4078.974 to 4143.715 / 4136.905 / 4076.802.
Vulkan 4424.393 / 4484.647 / 4700.204 to 4547.023 / 4302.668 / 4303.734.
Median +1.42% on DXR and -4.03% on Vulkan. Sequential groups and overlapping
ranges limit attribution. Retained for quality, no general speed claim.
Daylight numerical tests and standalone Blender map/metadata checks passed.
No new relevant source update at the study boundary (#52/#32 and sub1 #22
at 00155560). No imported external code or ledger advance.

## Preserve strokes and reduce daylight error

Classroom at 1920x1080, 512 spp, RTX 4070 Ti, same flat lighting, clamp,
camera, Standard display and 16-sample batches as above. Baseline here
includes the previously uncommitted stroke fix. The old 5x5 geometry-only
filter treated letters as coplanar noise. Fade ordinary smoothing out by
8 samples and use symmetric luminance differences below that. Preserve
the dominant-sample branch. In a second change test the brightness ratio
before fetching neighbor guides when ordinary smoothing is inactive.
With just that optimization the two 512 spp raw PFM files were each
byte-identical to their respective stroke-preserving baselines. No separate
timestamp for this kernel, so fewer logical loads do not prove a speedup.
Related reading on GPU stencil costs: [SVGF schedules](https://jcgt.org/published/0015/01/02/).

Use distance to the nearest point of the exported opening, normalized by
its half-extents product. Increase the sun proposal around the aperture,
vary it continuously on secondary paths and retain uniform support.
The primary switch at .96 is heuristic and can introduce a transition
under sample clamping. This uses the largest tagged portal, not exact
visibility or a full [portal-masked sampler](https://www.benedikt-bitterli.me/pmems.html).
Reject diffuse continuations sent through the unperturbed surface by a
bump normal. This is not a full correction for shading-normal transport.
Broad primary sun sampling was rejected: 64 spp DXR desk Y .162182 and
RMSE .154460. The tighter opening screen gave .127661 and .134752.
No named materials or camera-specific adjustments. No external code copied.

| 512 spp metric | DXR before / after | Vulkan before / after |
|---|---|---|
| Raw linear RMSE vs independent Cycles 1024 | .136511 / .126785 | .136415 / .126677 |
| Window Y (Cycles 512 .756382) | .637586 / .655011 | .637339 / .654776 |
| Desk Y (Cycles .116366) | .127634 / .127588 | .127440 / .127430 |
| Ceiling Y (Cycles .135966) | .147439 / .147456 | .147131 / .147141 |
| OIDN board MAE vs Cycles 512 OIDN | 10.959 / 10.950 | 10.867 / 10.862 |
| Resident GPU ms, three runs before | 4106.88,4211.58,4195.68 | 4491.46,4448.39,4412.00 |
| Resident GPU ms, three runs after | 4037.88,4038.07,4040.62 | 4278.30,4315.65,4365.41 |

Times exclude init, transfer, OIDN and saving. Consecutive groups, not
interleaved trials. Board region x625:1475 y248:663. At 128 spp the
desk increment from diffuse limit 0 to 2 was .025886 DXR and .025693
Vulkan, still above Cycles .017261. Previous .025926 and .025696.
This is not a meaningful fix for the secondary excess. Window increments
.258442 and .258406 vs .256391. The direct component is still low.

Optional final argument balanced on tools/oidn_probe.cpp with color only,
CUDA OIDN 2.5.1. Keep the default unchanged. On identical 512 spp HDR
inputs the nine warm medians including upload and download were 18.65 to
14.75 ms (DXR output) and 18.35 to 15.14 ms (Vulkan output).
Horizontal absolute luma differences on the lettering strip x705:1420
y318:367 and wooden chair region x1150:1310 y684:750 were 8.582/3.248
before and 8.584/3.227 balanced on DXR, 8.535/3.156 and 8.536/3.154
on Vulkan. These measure contrast, not legibility or texture fidelity.
Single scene; no general quality guarantee. Daylight tests passed.
Issue/source check unchanged (#52/#32, sub1 #22 at 00155560).

## Absorbing Mix Shader and emission isolation

Classroom, same RTX 4070 Ti, camera, depth 5, flat lamps, sky guide,
emissive surfaces and 32 batches of 16 samples at 1920x1080 as above.
The wall planks were assigned a constant fallback. Recognize a constant
Mix Shader with exactly one connected smooth diffuse closure. Bake the
image times its branch weight (the empty branch contributes zero).
Support black Overlay with an absent geometry attribute and positive
gamma. No object names or coordinates select this conversion. This is
a color bake only. A displacement atlas trial produced colored seams
on repeated UVs and was dropped. Re-export the blend to see the fix.

| Measurement | DXR before / after | Vulkan before / after |
|---|---|---|
| Linear RMSE vs independent Cycles 1024 | .126785 / .123963 | .126677 / .123864 |
| Desk Y (Cycles 512 .116366) | .127588 / .116623 | .127430 / .116483 |
| Window Y (.756382) | .655011 / .652592 | .654776 / .652369 |
| Ceiling Y (.135966) | .147456 / .144643 | .147141 / .144337 |
| Standard OIDN display MAE / 255 vs Cycles 512 | 11.528 / 8.888 | 11.460 / 8.828 |
| Resident GPU median ms | 4038.07 / 3960.34 | 4315.65 / 4151.76 |

Three consecutive draws per resident session, previous session as
baseline, no initialization, OIDN or file output. New ranges 3959-3973
and 4136-4177 ms. Do not infer causality or a general speedup from this
small cross-session difference. No shader change retained. Widening the
primary sun screen to .94 increased DXR raw RMSE from .123957 to .124066
with the atlas. A small panel proposal lifted window Y by only .000052.
Bypassing emission clamping for primary or delta rays also failed to
repair window Y. No scene exposure or light multiplier adjustment.

Run tests/studio_blender_maps.py with bpy and tests/studio_diffuse_energy.py
with both resident backends. The latter uses separate channels for surface
emission and analytic illumination. At rho=.25 and .8 maximum absolute
mean channel error was below .00004 on both APIs. This rules out a gross
double count in that fixture only, not shared-emitter MIS errors. See
[Veach ch. 9](https://graphics.stanford.edu/papers/veach_thesis/) and
[pbrt](https://pbr-book.org/4ed/Light_Transport_I_Surface_Reflection/A_Better_Path_Tracer).
No outside code imported. Source and issue check unchanged (#52/#32,
sub1 #22 at 00155560).

Diffuse-depth sensitivity at 128 spp (cumulative differences, not isolated
path AOVs): desk Y at limits 0/1/2 was .093984/.110015/.116637 DXR and
.094038/.109965/.116504 Vulkan vs Cycles .099179/.112764/.116440.
The 2 minus 1 increment fell from .007625 to .006622 DXR and .007535
to .006539 Vulkan vs .003676. The close total masks under-lighting at
depth 0. Window depth 0 was .395976/.395770 vs .500472, whereas the
2 minus 0 change was .256407/.256388 vs .256391. Investigate primary
visibility and direct illumination before changing indirect energy.

## Portal proposals and displacement on weighted diffuse images

Classroom, same RTX 4070 Ti, 1920x1080, depth 5, 32 x 16 spp,
--studio --studio-hair --studio-glass-normal --studio-analytic-lights
--studio-emissive-surfaces --studio-window-guide --studio-displacement-bump. No cycles-room preset.
Re-export the scene. Reference images reused with unchanged camera,
Standard display and color-only CUDA OIDN. No external code copied.
Related reading: [portal sampling](https://cs.dartmouth.edu/~wjarosz/publications/bitterli15portal.pdf)
and [surface gradients](https://jcgt.org/published/0009/03/04/).
The guide still samples one opening, not a portal-masked environment CDF.

The Blender camera hides the sky portal and exterior analytic light;
the world background is zero. Preserve this even where black is visible.
Avoid scoring the panel when the sun proposal overrides it. Apply the
existing solid-angle inversion to eligible shadowless rectangles too.
Increase the sun proposal near a portal and reduce its floor on indirect
paths. These are empirical mixture probabilities with reciprocal weights,
not intensity multipliers. Sample clamping still biases the estimates.
A stronger primary sun weight .875 combined with weaker secondary sun
sampling brought window Y down to .628 despite better global RMSE.
Rejected. No change to camera visibility flags.

For an image feeding both a weighted diffuse closure and linear height
via Multiply and Displacement, reuse the UV derivative bake. This is
bump only. No silhouette displacement, animated mapping or solution for
overlapping islands. Use half a texel on Vulkan, plus one guard texel
for resampled DXR layers. Half a texel alone left cyan lines on DXR.
Edge clamping sacrifices the outer strip of repeated tiles.

| 512 spp before / after | DXR | Vulkan |
|---|---|---|
| Linear RMSE vs Cycles 1024 | .123963 / .124282 | .123864 / .124271 |
| Desk Y | .116623 / .116525 | .116483 / .116503 |
| Window Y | .652592 / .658171 | .652369 / .658156 |
| Panel MAE vs Cycles 512 OIDN, 8 bit | 3.610 / 3.005 | 3.608 / 2.991 |
| Window display MAE | 13.832 / 13.898 | 13.816 / 13.889 |
| Global display MAE | 8.888 / 8.823 | 8.828 / 8.823 |

Panel x1250:1570 y550:595. Same desk/window masks as above. At 128 spp
window Y with diffuse depth limited to zero went from .395976 to .398038
on DXR and .395770 to .398047 on Vulkan vs .500472 in Cycles. This
includes direct illumination and is not a pure visibility AOV. Desk
increment between limits 1 and 2 moved from .006622 to .006617 and
.006539 to .006535 vs .003676. This change is too small to claim an
improvement to secondary transport. The gain in panel detail does not
resolve the remaining energy mismatch. Source and issue check unchanged
(#52/#32 and sub1 #22 at 00155560).

GPU milliseconds, resident three draws per session excluding file I/O.
The first single draws took 4138/4366 ms (DXR/Vulkan). During a slower
period the new medians were 9850/11608, then the previous revision
9665/10604, then the final build 9954/10562 (ranges 9797-10093 and
9002-11221). Load not controlled. No reliable speedup. A conservative
back-hemisphere panel test produced identical 512 spp PFM hashes on
both APIs but no stable timing benefit, so was removed. Keep the more
expensive displacement bake opt-in. Verified re-export hashes of the
scene, analytic lights and panel atlas. Blender mapping tests passed.

## Rectified portal experiment

Add --studio-portal-mask to the preceding Blender export command. Leave
it off for the previous sampler. The .rt hash matched between exports.
The seventh lamp V.w stores a negative marker and four 5-bit weights
instead of the two-band split. Older exports retain their old meaning.
This is an independent, reduced implementation inspired by
[Bitterli et al. 2015](https://www.benedikt-bitterli.me/pmems.html).
No external code imported. It supports the largest axis-aligned rectangular
opening with a sky probe and a free metadata lane. No full-resolution
summed-area table, multi-window union or dynamic sky updates.

Integrate positive sky luminance in solid angle over four cells in a
slope domain clipped to [-2,2] on each axis. At a diffuse hit, clip to
the projected opening and rectify each slope by t/sqrt(1+t*t). Invert
the two-column marginal then the two-row conditional. For slopes x,y
multiply rectified density by ((1+x*x+y*y)/((1+x*x)*(1+y*y)))^1.5.
Evaluate the same cosine mixture on both branches. Trace real geometry,
including frames and blinds. Keep camera and shadow flags unchanged.
No additional GPU resource. The clamp makes changing PDFs affect means.
The branch also attenuates the extra sun-selection probability at distant
secondary vertices. Final comparisons include both changes.

Primary-only angle sampling lowered DXR window Y to .657403. Extending
the rational map to secondary paths raised it to .662873 but increased
linear RMSE to .124782. Restrict secondary work to projected probability
at least .125 and primary to above .03125. CPU quadrature across four
masks and Blender packing checks passed (tests/studio_blender_maps.py).
Compiled and exercised shared code on RTX 4070 Ti DXR and Vulkan.
Sources/issues unchanged (#52/#32, sub1 #22 at 00155560).

Classroom, same 1920x1080 512 spp setup, independent Cycles 1024 HDR and
Cycles 512 Standard OIDN display references as above.

| Metric before / after | DXR | Vulkan |
|---|---|---|
| Window Y vs .756382 | .658171 / .661834 | .658156 / .661818 |
| Desk Y vs .116366 | .116525 / .116455 | .116503 / .116432 |
| Linear RMSE | .124282 / .124670 | .124271 / .124661 |
| Global display MAE | 8.823 / 8.808 | 8.823 / 8.809 |
| Window display MAE | 13.898 / 13.899 | 13.889 / 13.894 |

Paired GPU-only draws in two resident sessions A B B A A B, 16 spp x32
(tools/studio_portal_pair.py baseline.rt masked.rt). DXR median ms
4321.117 to 4331.206, range width 60.493 to 4.102. Vulkan 4586.904 to
4597.870, range width 89.777 to 60.309. Three draws cannot establish
load stability. No speed benefit; kept opt-in. At 128 spp the desk
difference between diffuse limits two and one rose from .006617 to
.006624 and .006535 to .006549 vs Cycles .003676. This is a cumulative
sensitivity test, not a pure bounce AOV. The excess remains unresolved.

## Textured Glossy and optional Beckmann

The Studio exporter recognizes isotropic Glossy fed by active-UV images,
Mix/Multiply, RGB curves and two-stop linear ramps with positive power.
Unsupported graphs fall through. Default approximation is GGX. Add
--studio-beckmann to the masked portal command above to retain authored
Beckmann on supported maps and bake Bump with quarter-octave world/UV
scale sharing. Use --studio-glossy-bump for per-mesh derivative bakes.
Shared slopes assume locally uniform UV scale, losing skew and anisotropy.
Atlas extra red near .75 with full metallic, zero skin and zero blue glow
is reserved in clear-shadow shaders. Legacy custom atlases with that exact
combination can collide. The new lobe uses constant Glossy color, projected
Beckmann NDF sampling, slope-derived PDF and separable rational Smith
masking. See [Walter et al.](https://www.cs.cornell.edu/~srm/publications/EGSR07-btdf.html).
Independent implementation, no imported code. Use roughness squared with
alpha floor .001 instead of .025. Reuse the sampled exponential tail for
the outgoing PDF. No such shortcut for arbitrary direct-light directions.

Classroom RTX 4070 Ti 1920x1080, depth five, 512 spp. Same Standard
color-only CUDA OIDN and saved Cycles references as above. Compare the
previous textured GGX without Bump to Beckmann with shared Bump. GPU
times from studio_portal_pair.py with both exports resident and three
draws each, no startup or output. Not isolated causes.

| Metric GGX / Beckmann | DXR | Vulkan |
|---|---|---|
| Median GPU ms | 4895 / 5230 | 4925 / 4897 |
| Raw RMSE vs Cycles 1024 | .12299 / .12618 | .12298 / .12623 |
| Standard display MAE vs Cycles 512 | 8.281 / 8.309 | 8.292 / 8.320 |
| Pipe patch x1360:1500 y695:738 MAE | 11.648 / 14.064 | 11.646 / 14.068 |

Scene PFM payloads were 685 MB for shared GGX without bump, 1549 MB
for per-mesh GGX bump and 857 MB for grouped Beckmann bump. Disk sizes,
not resident VRAM. Beckmann without bump alone also worsened the pipe
patch (13.829/13.831). The smooth-shaded Blender tube exports positions
and UVs without corner normals. Faceting is a possible remaining error,
not established by this comparison. Leave Beckmann opt-in. No reliable
speed win. Blender mapping tests passed. Sub1 d1d2c19a covers unrelated
numerics and motion bounds, not integrated. Issues #52/#32 and sub1 #22
unchanged.

## Studio split normals and zero contribution shadows

Same Classroom command as above, including --studio-beckmann and
--studio-portal-mask. Re-export the Blender scene. Smooth and custom
normals are written as independent OBJ corner indices, transformed
by inverse transpose. Flat triangles retain face normals. This routes
more triangles through OBJ and can change primitive order. The DXR
native hit code already interpolated normals. Restore the oriented
triangle plane for opaque ray offsets. Vulkan uses interpolated
vertex attributes for opaque shading before tangent-space bump.
Camera glass, fibers, other shader variants and singular transforms
are outside the validation here. The reflective continuation must
remain on the geometric front. This does not implement a full
[shadow terminator model](https://www.yiningkarlli.com/projects/shadowterminator/shadow_terminator_v1_1.pdf).
No external code copied.

Same RTX 4070 Ti, 1920x1080 at 512 spp and depth 5. Same independent
Cycles 1024 linear and Cycles 512 Standard OIDN display references.
No changes to materials, exposure or lights. Compare prior Beckmann
export to smooth Beckmann using the same new binaries in both sessions.

| Metric before / after | DXR | Vulkan |
|---|---|---|
| Linear RMSE | .126179 / .113807 | .126229 / .113801 |
| Display MAE | 8.309 / 7.562 | 8.320 / 7.569 |
| Pipe MAE, x1360:1500 y695:738 | 14.064 / 7.272 | 14.068 / 7.302 |
| Resident median ms, three draws | 5171 / 5051 | 4895 / 4955 |

Paired order ABBAAB with tools/studio_portal_pair.py. Excludes setup,
OIDN and file output. Ranges overlap. A separate single draw with the
same smooth scene, before / after skipping exactly zero computed RGB
Beckmann shadows, took 5398 / 5229 ms DXR and 5060 / 4819 ms Vulkan.
PFM hashes matched within each API. These isolated observations are
insufficient for a general speed claim. No epsilon cutoff applied.
Index sharing reduced OBJ from 211593784 to 155756838 bytes and normal
rows from 1670142 to 322530 with identical expanded face data. Counts
are relative to the unshared smooth export, not the old flat scene.
Run tests/studio_corner_normals.py using standalone bpy to check split
indices and nonuniform scale. Issue and source refresh unchanged
(#52/#32, sub1 #22 at d1d2c19a).

## Corner frame height bake (experimental)

Add --studio-tangent-bump to the previous --studio-beckmann export.
For supported glossy height maps the exporter interpolates Blender loop
tangents and split normals at texel centers, solves the two directional
derivative constraints, and changes basis to the projected triangle U
frame used by both existing GPU shaders. A tangent rotation cancels in
exact arithmetic for a scalar height field. This does not transport full
Mikk frames to runtime or implement arbitrary RGB normal maps. Flat faces
retain face derivatives. Overlapping UVs overwrite earlier slopes, tiny
faces can miss all texel centers, and the filter differs from Cycles.
See [Mikkelsen 2020](https://jcgt.org/published/0009/03/04/) for surface
gradients. Independent implementation using existing bake_detail.

RTX 4070 Ti, Classroom, 1920x1080, 512 spp, depth 5, 16 batches, same
resident binaries. Previous grouped smooth export vs corner bake,
tools/studio_portal_pair.py ABBAAB, three draws per variant. Median GPU
ms exclude export, initialization, OIDN and saving. Same saved Cycles
references and pipe rectangle as above. No scene overrides.

| Previous / corner | DXR | Vulkan |
|---|---|---|
| GPU ms | 5453 / 5891 | 4866 / 5005 |
| Raw HDR RMSE vs 1024 spp | .113807 / .113849 | .113801 / .113843 |
| OIDN Standard MAE vs 512 spp | 7.562 / 7.565 | 7.569 / 7.573 |
| Pipe MAE | 7.272 / 7.307 | 7.302 / 7.305 |

Keep opt-in only. Scene PFM files grew from 857 to 1549 MB on disk.
No measured quality win. GPU ranges overlap on Vulkan. Mapping and
corner normal tests passed. Issues #52/#32 and sub1 #22/#10 unchanged.
Sub1 63cb3cd5 concerns Julia polynomial bounds and tensor algebra,
not ported or benchmarked here.

## Layered UV color on Studio surfaces

Use --studio-layered-color with tools/render.py on Blender input or with
blender_geometry.py. The shared importer bakes active UV images, linear
POINT/CORNER paint, Overlay, constant Bright/Contrast, two-stop linear
ramps and RGB curves into the existing Studio atlas where supported.
Glossy uses the existing metal and bump encoding. Diffuse plus neutral
gloss uses the authored mixture weight and spatially varying neutral
gloss. No scene, camera or material name selects the conversion.

This is an approximation. UV collisions keep the last triangle, uncovered
paint defaults to neutral, and filtering a baked nonlinear graph differs
from evaluating it on filtered inputs. Mixed closure normals and displacement
are not encoded by this diffuse/gloss sentinel. A missing attribute or
unsupported graph falls through to the previous importer. See
[Avoiding Texture Seams by Discarding Filter Taps](https://jcgt.org/published/0002/02/07/)
and [pbrt texture filtering](https://www.pbr-book.org/4ed/Textures_and_Materials/Texture_Sampling_and_Antialiasing)
for filtering considerations. No external code incorporated.

Classroom, RTX 4070 Ti, Studio analytic lights, hair, glass normal,
emissive surfaces, window guide, displacement bump, portal mask and
Beckmann, default box filter. 1920x1080, depth 5, seed 42, 32 x 16 spp,
tools/studio_visibility.py base, DXR guided and Vulkan oriented64.
Three resident GPU draws per variant, median ms excludes load, output
and OIDN. Separate runs, no claim of statistical significance. Re-export
with the option off matched prior scene.rt, obj, wfl and PFM maps bytewise.

| API | ms off / on | HDR RGB RMSE vs Cycles 1024 off / on | Standard OIDN MAE vs Cycles 512 off / on |
|---|---:|---:|---:|
| DXR | 5149.5 / 5626.8 | .113807 / .113723 | 7.562 / 7.449 |
| Vulkan | 4837.1 / 4896.5 | .113801 / .113713 | 7.569 / 7.450 |

Display RGB MAE in 8-bit levels, rectangles from top left, including surrounding pixels.

| x y w h | DXR off / on | Vulkan off / on |
|---|---:|---:|
| Leather 748 501 22 10 | 16.83 / 7.93 | 16.83 / 7.99 |
| Pole 737 610 5 18 | 7.40 / 2.11 | 21.15 / 2.07 |
| Clasp 752 514 9 7 | 28.62 / 21.08 | 28.66 / 21.01 |
| Door 240 260 150 460 | 9.30 / 7.01 | 9.36 / 7.07 |

The clasp still lacks the bright reflected highlight. Keep opt-in for
quality. Albedo bindings grew from 62 to 81. An earlier indiscriminate
per-mesh bake produced 419 PFMs, exceeded the 255 DXR map limit and
failed Vulkan allocation. Restricting conversion to Overlay or glossy
ramp candidates avoids that failure here. An additional tangent-bump
variant used 136 bindings and took 6191 / 4895 ms DXR / Vulkan.
No new relevant issue or sub1 update at review (63cb3cd5).

## Painted surface detail experiment

Use --studio-layered-detail (implies layered color in Studio) with the
preceding Classroom configuration. Rebuild both wave shaders before using
the new maps. Non-emissive diffuse/Beckmann pairs mark the auxiliary
quadrant (1,0,.45) and repurpose the emission tile for shared normal XY
and neutral reflection. Older readers could treat this as emission.
Narrow pure Beckmann bump maps with both components bounded by 1/64
encode XY around byte 128 with scale 8128 and tag .625. This reduces
rounding error without adding a texture fetch or changing tile size.
The bake samples non-integral linear-filter reductions at texel centers
in linear RGB. Linear displacement gets a fixed separable binomial
prefilter before UV differentiation, not ray differentials. Unsupported
graphs retain the previous fallback. No scene-specific overrides.
Related reading: [surface gradients](https://jcgt.org/published/0009/03/04/)
and [Cycles bump](https://github.com/blender/blender/blob/main/intern/cycles/kernel/svm/bump.h).
Independent changes to the Studio bake and shaders, no external code used.

RTX 4070 Ti, same previous 512 spp protocol and regions. Baseline
re-rendered with the first detail-capable shaders and previous maps.
Three resident draws, ms median, excluding startup, OIDN and output.
The final Vulkan run also enables the existing --daylight-pso, so
the timing change cannot be attributed to material work alone.

| GPU | Previous | Bump | + narrow XY | + filtering (Vulkan also daylight) |
|---|---:|---:|---:|---:|
| DXR | 5736.73 | 5696.62 | 5715.83 | 5718.35 |
| Vulkan | 4898.53 | 4898.78 | 4933.48 | 4846.62 |

Previous to final, DXR / Vulkan separately. Standard OIDN MAE against
Cycles 512, linear HDR RMSE against Cycles 1024.

| Metric | DXR | Vulkan |
|---|---:|---:|
| HDR RMSE | .11372271 to .11372206 | .11371321 to .11371233 |
| Display MAE | 7.44884 to 7.44954 | 7.45047 to 7.45105 |
| Leather | 7.93 to 8.08 | 7.99 to 8.19 |
| Clasp | 21.08 to 21.71 | 21.01 to 21.95 |
| Door | 7.006 to 7.014 | 7.070 to 7.073 |

Mean absolute vertical neighbor difference on leather (8-bit RGB
average) moved from 1.879 to 1.295 and 1.931 to 1.350 vs Cycles
1.057. This is a local contrast statistic, not evidence of correct
geometry. Peak linear RGB mean on the clasp is .162 and .169 vs .965
in the reference. Reflection is missing before denoising. The new
encoding alone did not fix it. Keep opt-in, no reliable general speedup.
Blender graph checks and selected DXIL/SPIR-V qualityglass variants
tested, not all shader permutations. Issue and sub1 checks unchanged.

## Narrow Beckmann reflection of analytic rectangles

Cycles 256 spp CPU border, Classroom, 1920x1080, top-left pixel
(754,516), RGB mean before denoising and display. Reproduce with Blender
Python running experiments/renderer-performance/blender_pixel_lights.py
main.blend 754 516. Only the diagnostic disables lights. With all sources
0.89957, without the chalkboard area lamp 0.06369, without the exterior
panel 0.90375, without sun 0.89721, one bounce 0.89452. Differences
include sampling noise. This isolates a direct glossy reflection.
A geometric mirror ray alone misses the lamp because Blender analytic
lamps are not mesh triangles.

Native Studio now checks the existing primary Beckmann direction against
one-sided rectangles for alpha below .02 with 1-32 lights. A hit uses
the BSDF continuation weight, lamp smoothing, shadow flag and visibility.
Skip rectangle NEE for that lobe so no contribution is counted twice.
Other light types retain their original discrete probabilities. The old
NEE-only estimator could miss the narrow peak and then clip rare large
samples. The experiment changes sampling and the location of clamping
together and does not isolate the bias of each. No claim of unbiased
transport with clamping. Compare [pbrt MIS](https://www.pbr-book.org/4ed/Light_Transport_I_Surface_Reflection/A_Better_Path_Tracer)
and [Cycles surface integration](https://github.com/blender/blender/blob/main/intern/cycles/kernel/integrator/shade_surface.h).
Independent implementation, no external code imported.

With --studio-layered-detail, missing named geometry paint in a supported
mixed UV graph supplies black before the ramp. Four of six parts using
the same painted door material had no color layer. Pure glossy graphs
keep their old fallback. No object, material, scene or pixel selection
in production. Same settings as previous filtered run including Vulkan
daylight PSO. Saved previous 512 spp films vs new 512 spp, same OIDN
Standard display and earlier rectangles. Cycles 1024 linear reference.

| Metric | DXR before / after | Vulkan before / after |
|---|---:|---:|
| Clasp linear peak, reference .965 | .162 / 1.102 | .169 / 1.081 |
| Clasp display MAE | 21.71 / 10.95 | 21.95 / 11.03 |
| Door display MAE | 7.01 / 4.79 | 7.07 / 4.85 |
| Leather display MAE | 8.08 / 8.10 | 8.19 / 8.21 |
| Full display MAE | 7.44954 / 7.32592 | 7.45105 / 7.32721 |
| Full HDR RMSE | .113722 / .113612 | .113712 / .113601 |

RTX 4070 Ti resident GPU medians of three, excluding setup, OIDN and
saving. Prior session baseline DXR 5718.35 ms, Vulkan 4846.62 ms.
Initial native gate 6099.31 / 4831.17 ms, combined flag and unsigned
range check 6082.08 / 4820.04 ms. Identical first-draw PFM hashes
between the two fixed variants. DXR remains 6.36% slower and Vulkan
0.55% faster than the previous session, with no confidence claim for
sub-percent timing changes. Reflection-only exploratory DXR trial with
old maps and no native gate took 5720.65 ms, not a controlled attribution
of overhead. Retain for reflected-light correctness. Blender graph tests
passed. Only selected qualityglass shader variants and beauty tested,
not full AOV, other permutations or other GPUs. Sub1 tip 63cb3cd5
and latest issues unchanged, no new source revision marked reviewed.

## Classroom film sampling and mapped-surface timing

RTX 4070 Ti, 1920x1080, seed 42, depth 5, 32 x 16 spp, three resident draws
(median GPU ms excluding load, OIDN and save). DXR guided, Vulkan oriented64
with daylight PSO. Same abb9cfa shader and stage timers, swapping only exports
71 and 74, reproduced 5680.35 -> 6039.14 ms (+6.32%) on DXR. Intersection
1178 -> 1168, shading including light selection 3716 -> 4079.5, shadow
765 -> 770 ms (approximate independent medians). Same 607364 triangles,
1002 additional mapped triangles, 81 -> 87 maps after restoring paint graphs.
The changed input is sufficient to reproduce the regression. This does not
isolate texture stalls from changed throughput and subsequent shading.
Reordering images or descriptors yielded 6095 or 6103 ms. Narrowing the
panel test did not help (6118 ms). No demonstrated speed recovery.

On the previous layered-detail, Beckmann, portal, analytic and emissive setup,
add --studio-film-filter --studio-share-maps --studio-filter-displaced-color.
Gaussian jitter uses width/4 (Classroom width 1.5), independent Box-Muller
sampling rather than the finite Cycles table. Requires a spare pair of metadata
lanes in analytic lamp 10, otherwise retains box sampling. The optional color
filter follows the periodic displacement prefilter and can soften detail.
Sharing identical maps removed five 2048-square RGBA8 layers (80 MiB logical
DXR storage, not measured peak VRAM), identical DXR HDR with Gaussian alone
versus Gaussian plus sharing. No scene identifiers participate.

| API | previous ms (previous run) | new ms | linear RGB RMSE before/after | Standard OIDN MAE before/after |
|---|---:|---:|---:|---:|
| DXR |6082.08|6096.51|.113612 / .113369|7.326 / 7.267|
| Vulkan |4820.04|4859.14|.113601 / .113358|7.327 / 7.269|

Saved Cycles references: 1024 spp linear, 512 spp display (8-bit).
Peak linear channel-average at (752,514), 9x7, Cycles .965, DXR 1.102 ->
1.013, Vulkan 1.081 -> 1.006. Leather (748,501), 22x10, display MAE
8.095 -> 8.086 and 8.211 -> 8.118. Mean absolute vertical display intensity
difference 1.291 -> 1.276 and 1.274 -> 1.285 vs 1.057. Pole MAE worsened
2.15 -> 2.60 and 2.12 -> 2.62. Keep opt-in. Peak agreement after reconstruction
does not establish BSDF agreement. No new Mitsuba or CPU render.
See [Cycles film](https://github.com/blender/blender/blob/main/intern/cycles/scene/film.cpp)
and [Mitchell and Netravali](https://www.cs.utexas.edu/~fussell/courses/cs384g-fall2013/lectures/mitchell/Mitchell.pdf).
Issue heads #52 and sub1 #22, sub1 63cb3cd unchanged, no new port.

## Constant Studio tiles and mixed glossy closures

Use the previous Classroom setup plus --studio-constant-tiles with
--studio-layered-color and --studio-layered-detail. The generated mapStudio
descriptor otherwise has white diffuse RGB. The normal Wavefront shader
uses R=.125 for uniform RG properties with zero skin, R=.25 if the entire
auxiliary glow/normal/tint tile is also zero. GB carry roughness and mix
probability. The standalone experimental wave-share variant retains atlas
reads. No atlas storage is removed. Export rereads and scans the generated
PFMs. For 12 descriptors this changes four texture calls to three and for
15 to two, out of 64 Studio maps. These are source counts per evaluation,
not hardware traffic or an estimate weighted by pixel frequency.

The asset uses Diffuse + Glossy mixes (leather Beckmann 1%, wood GGX 2%).
Respect those weights instead of introducing an extra varnish closure.
See [Cycles nodes](https://github.com/blender/blender/blob/main/intern/cycles/scene/shader_nodes.cpp)
and [Jakob et al.](https://rgl.epfl.ch/publications/Jakob2014Comprehensive)
for the distinction between mixing closures and simulating layered transport.
No external implementation imported. With a sampled normal/tint tile retain
the prior UNORM8 grid. For example 1% rounds to 3/255. Without this tile
keep the authored float. This is a precision change, not bit equivalence.

RTX 4070 Ti, 1920x1080, seed 42, depth 5, 32 x 16 spp. Resident median
of three GPU draws in ms with stage timers, DXR guided and Vulkan oriented64
daylight PSO. Excludes import, OIDN, display and save. Baseline is the
preceding run, not interleaved. No claim of statistical significance.

| Mode | DXR | Vulkan | leather MAE DXR / VK | pole MAE DXR / VK |
|---|---:|---:|---:|---:|
| previous |6096.51|4859.14|8.086 / 8.118|2.604 / 2.622|
| float constants |5966.78|4762.28|8.429 / 8.492|2.474 / 2.407|
| float + GGX bump + tangent bake |5874.83|4713.95|8.311 / 8.355|2.956 / 2.885|
| constant tiles, mixed precision |5859.34|4746.72|7.838 / 7.891|2.467 / 2.415|

Final ranges 5855.52–5904.90 and 4744.68–4769.96. Shading medians
3917.05 and 2690.77. DXR remains 3.15% above the older 5680.35 ms
export missing paint graphs. Same saved Cycles references and crops as
above. Final display MAE 7.26660 / 7.26888, clasp 9.587 / 9.434.
Linear RMSE .113369115 / .113357620, essentially flat but slightly worse.
Leather vertical intensity differences 1.290 / 1.259 vs 1.057 Cycles,
so the small color gains do not establish improved fine detail. Single seed.
Keep both modes opt-in. --studio-ggx-mix-bump also tests corner tangents
(face derivatives on unsupported polygons) and the .55 GGX normal tag.
It lost on the pole. No CPU/Mitsuba comparison in this GPU pass.
Issue heads #52, sub1 #22, sub1 63cb3cd unchanged since last check.

## Studio attribute packing, rare gloss and near-field panel proposals

Classroom, RTX 4070 Ti, 1920x1080, 512 spp (32 x 16), seed 42 depth 5.
Same 79 export settings, resident stage timers, 3 GPU draws per median.
DXR guided, Vulkan oriented64 daylight PSO. Saved Cycles 1024 linear
and 512 Standard/OIDN display references. No new Cycles, CPU or Mitsuba run.
No import, OIDN or file output in GPU times. Runs were sequential, so
small timing differences cannot establish individual wins.

| Blender export options in addition to constant tiles | DXR ms | Vulkan ms |
|---|---:|---:|
| baseline remeasured |5921.39|4733.82|
| --studio-pack-attributes |5340.55|4263.25|
| also --studio-stratify-gloss |5245.74|4288.99|
| also --studio-local-panel with --studio-window-guide |5236.23|4180.87|

The first pair used the same shader. The last row includes a shader rebuild
for proximity sampling. Its ranges were 5234–5263 and 4174–4206 ms.
An early pilot that repacked a shared texture after deduplication left one
alias stale. Excluded it and repeated packing before deduplication. The
stratification-only input matches this corrected export for all referenced
maps except for the intentional descriptor flag. Existing wave-share tests
still read all tiles. Use matching Studio shaders for these opt-in exports.

Of 64 Studio descriptors, 18 more have constant properties and empty auxiliary
data, 19 store variable roughness beside normal XY, 12 move tint and slopes
into one RGB sample. With 15 existing constant cases this gives 64 two-read
paths instead of 37 four-read, 12 three-read and 15 two-read paths. These
are source reads, not hardware counters. No VRAM reduction claimed.
Shading includes light selection. Export adds an atlas scan and repacking.

For rare packed Beckmann mixes use a shifted odd permutation of 256 strata
per pixel and bounce. At fixed probability 3/255 a CPU float32 check on
65536 pixel IDs and 512 draws gave count variance .02336 vs 5.899 for
independent-style hashes. This does not measure image variance. Single-seed
leather MAE 7.838 -> 7.836 / 7.891 -> 7.836, vertical contrast raw
4.116 -> 4.074 / 4.133 -> 4.051 vs 3.281. OIDN contrast worsened
1.290 -> 1.384 / 1.259 -> 1.316 vs 1.057. Keep stratification experimental.

The fractional dominant slot encodes the strongest shadow-casting area
candidate (1-based index / 256). Near a front-facing rectangle, bias the
proposal toward it by squared distance to the closest point, retaining
at least 1/8 uniform probability. Reuse the existing PMF correction and
solid-angle sampling. Clamping makes the expected value proposal dependent.
No light power change. The selected panel may be occluded or a poor choice.
Only primary diffuse daylight paths with window metadata use this hint.

Diagnostic band x=830..1209, y=396-round(.026*(x-830)) plus 0..7.
DXR 64 spp linear channel mean .26246, panel disabled .10939, no direct
clamp .63816, shadows disabled on that panel .29107. Disabling the clamp
raised the board 28 rows lower to .18067 vs Cycles .15490. At 512 spp
the combined mode moves the band from .2622/.2623 to .6320/.6323 vs
Cycles .6384, board .1524. The housing 16 rows above stays too bright
(.436 vs .350). Full-image linear RGB RMSE .113369/.113358 -> .110237/.110226,
display MAE 7.267/7.269 -> 7.036/7.040. No default changes.

References: [PBRT stratification](https://pbr-book.org/3ed-2018/Monte_Carlo_Integration/Careful_Sample_Placement),
[Ureña et al.](https://blogs.autodesk.com/media-and-entertainment/wp-content/uploads/sites/162/egsr2013_spherical_rectangle.pdf),
[Cycles shader selection](https://github.com/blender/blender/blob/main/intern/cycles/kernel/integrator/surface_shader.h).
Independent implementation. Issue heads #52 and sub1 #22 and sub1 tip
63cb3cd unchanged, no new source adopted.

## Loss-aware lamp pilot and sparse glossy sampling

Run python experiments/renderer-performance/studio_lamp_energy.py scene.rt
--allocate [--backend dxr|vulkan] on an unmodified Studio window-guide export.
This is an offline pilot, two 48 spp transport passes per API plus host
layer reduction. It writes new sibling scene-adaptive-API.rt and .wfl
files and does not update existing profiles or track changes during rendering.
Recompute after edits. Requires 6–15 analytic lights and standard sample limits.
The two highest positive deficits times retained fraction receive square-root
weighted bonuses (default 4/64 total). A negative 24-bit integer in the guide
slot stores four one-based indices and two budgets, each four bits. Only
primary diffuse daylight draws with mass < .5 and no temporal adaptation
use the bonus. The uniform tail retains support. Sum all PMF terms when
IDs coincide. The original clamp stays active, so the expectation may change.
No claim of unbiased recovery. The existing paired measurement is extended
with explicit signed loss and proposal generation, not a per-frame counter.

Classroom RTX 4070 Ti. Before/after spatial mean luminance (48 spp pilot):
DXR sun .06678/.03912, shadowless exterior panel .06155/.000390,
board panel .00837/.00514. Vulkan .06670/.03912, .06156/.000390,
.00837/.00514 respectively. Both produced the same guarded profile.
Diagnose all lights including indirect transport before assuming the worst
global loss belongs to a visible surface.

1920x1080, 512 spp (32 x 16), depth 5 seed 42, resident 3-draw GPU medians
excluding pilot, export, readback, OIDN and save. Same guided/oriented64
and Vulkan daylight setup. Saved Cycles 1024 linear and 512 display references.

| Mode | DXR / Vulkan ms | Linear RMSE DXR / Vulkan | OIDN display MAE |
|---|---|---|---|
| raw deficit 16/64 (early trial, all primary finishes) |5363 / 4255|.118360 / .118344|7.877 / 7.878|
| raw plus glossy boost |5374 / 4247|.118360 / .118344|7.875 / 7.876|
| guarded 4/64 diffuse only |5391 / 4294|.113140 / .113127|7.372 / 7.374|
| final shader, previous settings |5391 / 4317|.110237 / .110226|7.036 / 7.040|
| final shader, glossy boost only |5391 / 4298|.110237 / .110226|7.036 / 7.040|

The guarded pilot improved DXR mean RGB .22050 -> .22508 (reference .22491)
but worsened spatial error. Leave it experimental. The early raw trial
predates the diffuse guard. Final shader skips redundant shadowless queue
writes and rejects diffuse rectangles entirely below the horizon with a
scale-dependent margin. Baseline and boosted HDR each matched the prior
corresponding images exactly after horizon rejection. No repeatable overall
speed win: previous session 5236/4181 ms was faster, not an interleaved run.

Add --studio-boost-gloss to the previous stratified packed export. Descriptor
.875 boosts rare Beckmann probabilities p below .125 to q=min(.25,4p).
Multiply throughput by p/q or (1-p)/(1-q). This preserves the mixture before
nonlinear limits. Leather MAE raw 8.617 -> 7.633 / 8.618 -> 7.586, OIDN
7.836 -> 6.698 / 7.836 -> 6.718. Clasp 9.354 -> 8.698 / 9.439 -> 8.899.
Leather vertical difference after OIDN 1.384 -> 1.522 / 1.316 -> 1.375 vs
1.057. Keep optional. One seed cannot establish image variance. No CPU
renderer or Mitsuba rerun. The re-export matched all 92 input files.

Related [adaptive direct illumination](https://cgg.mff.cuni.cz/~jaroslav/papers/2016-directillum/index.htm)
and [Cycles light tree](https://github.com/blender/blender/blob/main/intern/cycles/kernel/light/tree.h).
Independent two-leader heuristic, no external code port. Issue heads #52,
sub1 #22 and sub1 63cb3cd unchanged.

## Spatial clamp pilot and rare glossy draws

Run studio_lamp_energy.py SCENE --spatial NEW_DIRECTORY --correct-spatial
on a Studio Gaussian export. Matched 48 spp light layers are reduced on CPU
to 32 px tiles. Edge tiles count by area. The largest positive shadowless
panel loss selects a 4x4 mask (tile centers, at least 1/16 of that loss
per selected cell). The Gaussian tag carries the lamp index and mask for
up to 64 lamps, requiring the existing ten-lamp metadata layout. Regenerate
after camera or scene edits. Only primary unshadowed draws return 1/64
of excess, capped at the limited contribution. This is biased and experimental.
The pilot includes indirect paths, so it cannot isolate the primary deficit.

The shared material decoder reads packed tint and slopes directly. For
packed stratified Diffuse/Glossy mixes use --studio-boost-gloss-8x instead
of --studio-boost-gloss to increase rare Beckmann draws with inverse
probability compensation (25% cap). Clamping after weighting can still
change the mean. No material names or image coordinates enter selection.

Classroom 1920x1080 RTX 4070 Ti, depth 5, 32 x 16 spp, studio_visibility.py
base --stages (Vulkan --daylight-pso). Median of three resident draws in ms,
excluding pilot, setup, OIDN and output. Saved Cycles 1024 spp linear RGB
RMSE reference and 512 spp Standard OIDN RGB MAE reference (0-255).
A/B used exported scene copies with only the tested metadata changed.

| mode | DXR ms | Vulkan ms | RMSE DXR / Vulkan | MAE DXR / Vulkan |
|---|---:|---:|---|---|
| previous 4x, archived |5399.36|4278.57|.110237 / .110226|7.0355 / 7.0398|
| direct decode 4x |5338.10|4241.12|.110237 / .110226|7.0351 / 7.0390|
| 4x + spatial |5325.48|4244.28|.110822 / .110811|7.0704 / 7.0735|
| 8x + spatial |5321.29|4227.40|.110822 / .110811|7.0690 / 7.0717|
| 8x alone |5318.10|4229.61|.110237 / .110226|7.0349 / 7.0379|

Lamp 10 mean Y fell from .061555 to .000390 on DXR and .061562 to
.000390 on Vulkan. Cycles also clamps this lamp heavily. Spatial recovery
raised upper-right (1440,0,480,270) linear RMSE from .21973 to .22439
on DXR and .21972 to .22438 on Vulkan. Reject for parity. Bag region
(680,420,120,220) MAE dropped from 4.8524/4.8528 to 4.6784/4.6766
with 8x alone. Keep optional: one scene and seed, timing ranges overlap,
archived timings are not interleaved controls. No change to BSDF colors.

Related reading: [Zirr et al.](https://cg.ivd.kit.edu/publications/2018/rwmc/reweighting-fireflies-preprint.pdf)
and [Cycles film](https://github.com/blender/blender/blob/main/intern/cycles/kernel/film/accumulate.h).
Independent bounded experiment, no external code imported. Issue heads #52
and sub1 #22 unchanged (63cb3cd). Source sweep incomplete because
ingowald/optix7course master returned HTTP 422.

## A fixed lamp versus the current favorite

Rechecked the [Cycles flat distribution](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/scene/light.cpp#L388-L410)
and [DeCoro et al.](https://gfx.cs.princeton.edu/pubs/DeCoro_2010_DOR/outliers.pdf).
Outlier rejection after sampling and changing the proposal are different
operations. No external code was integrated. With explicit lights and mesh
emission in this tree-off scene, Cycles gives each explicit light 1/10
conditional on that family (1/20 overall). These are source-derived,
not instrumented Cycles picks. Studio conditions on lamps and scales
the direct and indirect caps by the lamp family mass (5.5/3 before
scaling, in average absolute RGB units).

Corrected the diagnostic: the previous alpha sums tracked a moving
favorite and were rescaled when effective sample counts varied. Count
actual primary draws, sum the conditional PMF of the original leader
(or lamp one for a zero slot), and count selections of that same ID.
Do not compare the old moving-favorite counter with a fixed-light PMF.
The RGB film is independent of these counters. Rebuild lightlayers before
using studio_lamp_energy.py. 48 spp paired transport probe, guided 8x:

|API|clamped draws|predicted / observed lamp 10|unlimited / limited lamp 10 Y|
|---|---:|---|---|
|DXR|93166813|.263902 / .263897|.061375 / .00038987|
|Vulkan|93168734|.263895 / .263890|.061385 / .00039025|

The previous 32 spp Cycles group probe measured .062686 / .00039114.
These are scene means, not equality at each receiver. Conditional mass
varies spatially and many selected lamps contribute zero. At a fixed
receiver with nonnegative contribution x, p min(x/p,C) = min(x,p C).
Thus correcting the PDF does not preserve a clamped expectation.

### Proposal controls

Use studio_lamp_energy.py SCENE --write-proposal MODE on a window guide
export. Keeps portal sampling, radiance and source clamps unchanged.
sun-only removes panel bonuses, indirect-sun also disables the primary
sun bonus, uniform disables all three. The fractional sun ID is a
secondary-only flag. Original integral IDs retain their meaning.

Classroom RTX 4070 Ti, 1920x1080, 512 spp, depth 5, 8x glossy proposal.
Upper right 480x270, raw Y and linear RGB RMSE vs archived 1024 spp
Cycles (mean .541957), Standard OIDN MAE vs archived 512 spp Cycles.
Region used only for evaluation. Each pair is DXR / Vulkan.

|mode|Y|RMSE|display MAE|resident ms|
|---|---|---|---|---|
|previous guided|.533842/.533834|.219733/.219721|12.57/12.57|5318/4230|
|sun-only|.533841/.533834|.219732/.219721|12.57/12.57|5390/4248|
|indirect-sun|.528103/.528096|.233065/.233054|12.67/12.67|5378/4300|
|uniform|.456555/.456557|.238948/.238949|10.09/10.09|5393/4328|

In this ordered ablation, secondary sun selection accounts for ~93% of
the change in mean Y from sun-only to uniform. This is not a fraction
of the total reference error. Matching the discrete proposal alone makes
the linear comparison worse even when display MAE improves. Retain guided
sampling. Remaining spatial errors can include visibility, BSDF, emitter
sampling and filtering. This experiment does not isolate all of them.

### Rare glossy sampling

--studio-boost-gloss-16x uses the same 25% cap and likelihood ratios as
8x. Twelve packed materials qualified. Lobe selection now draws the fallback
random variate only if needed. A panel side test precedes the facing PDF.
Compare the same final binaries with tools/studio_visibility.py base
--stages (Vulkan --daylight-pso), 3 resident draws, median, 32 x 16 spp,
excluding loading, pilot, readback, OIDN and file output. One seed.

|API / proposal|ms|linear RMSE|display MAE|bag MAE|leather MAE|
|---|---:|---:|---:|---:|---:|
|DXR 8x|5368.45|.11023695|7.03489|4.67838|3.93030|
|DXR 16x|5386.58|.11023733|7.03314|4.57018|1.91364|
|Vulkan 8x|4248.45|.11022558|7.03787|4.67659|3.91667|
|Vulkan 16x|4249.48|.11022580|7.03676|4.56827|1.85000|

Bag (680,420,120,220), small leather detail (748,501,22,10).
No demonstrated speedup. Retain 16x only as an option: slight full-frame
linear regression, local display improvement, no evidence of convergence
across seeds. Cycles 512 spp archived OptiX render-and-write 23.651 s
is not a resident timing. Tested exported scenes with metadata substitutions
and verified proposal generation and atlas packing independently.
Issue heads #52 and sub1 #22 unchanged, sub1 63cb3cd. The source sweep
still stops at the unavailable ingowald/optix7course master branch.

## Distant sun and small tangent normals

The source sun has shadows and MIS enabled, full angle 0.02999775 rad.
[Cycles distant sampling](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/light/distant.h)
draws a uniform cone. [Normalization](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/scene/light.cpp#L1169-L1182)
for a normalized lamp divides by projected solid angle.
[Cycles surface NEE](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/integrator/shade_surface.h#L342-L344)
includes MIS in the contribution. The Studio explicit sun has no matching
BSDF-hit estimator. Do not apply an unmatched MIS discount to its NEE.
For equal sample counts, cosine-only competitor, sun selection p=.05,
half angle a, the PDF ratio is at most 4 sin²(a/2)/p. The power heuristic
discount is below .0021% for this diffuse case, not a bound for glossy
or specular paths. With a limit C and nonnegative fixed contribution x,
p min(x/p,C)=min(x,p C). Changing p can change the clipped mean even
when the MIS discount is tiny.

Studio now draws the normalized sun using t = u sin²(a)/(1+cos(a)),
sin²(theta) = t(2-t), weight 2/(1+cos(a)). This avoids small angle
subtraction and skips finite-light distance normalization. The old
projected distribution and new one have equal unclamped normal irradiance.
This does not implement a second estimator for solar disk hits.

Use --studio-fine-mix-normals with --studio-boost-gloss-16x and the
existing packed stratified settings. At export, bound both tangent
components over the complete mixed material atlas. For peaks <=1/32
or <=1/2, encode 128 + (4064 or 254) x. Fall back to ordinary XY if
wider. Same two bytes, one scale per filtered tile. Skip tangent
reconstruction for decoded flat normals. See [Mikkelsen](https://jcgt.org/published/0009/03/04/)
for background on surface gradients. No external code imported.
On the twelve qualifying atlases, simulated nearest-byte XY RMSE ranged
.00227–.00386 before and .000031–.00114 after. This checks component
quantization only. It does not establish a corresponding image gain.

Use studio_lamp_energy.py SCENE --write-proposal tempered-sun or
strong-sun to multiply the secondary bonus by .875 or 1.125 (cap .9375).
The primary proposal, emitter power and uniform support remain unchanged.
These optional modes are encoded by quarter and three-quarter ID offsets.
Tests use copies of the previous 16x export with the new packer applied
to its float normal tiles. No evaluation regions enter shader decisions.
The indirect-off control only clears the indirect clamp in the WFL.

### Factorial check in Cycles

Run cycles_area_probe.py main.blend scratch.exr sun EXR_PYTHON with bpy
4.3.0 and OptiX. RTX 4070 Ti, 1920x1080, 32 spp, depth 5, tree off,
direct cap 5.5, no adaptive sampling or denoising. Each run isolates
the sun via a light group. Source MIS is enabled. Mean linear Y:

|MIS|indirect limit|sun full|sun upper right|beauty upper right|
|---|---:|---:|---:|---:|
|on|3|.029903115|.042608655|.542499108|
|off|3|.029903136|.042608665|.542499118|
|on|off|.049688018|.157713101|.691456138|
|off|off|.049696995|.157713734|.691456770|

At this seed, MIS barely changes the capped mean. Removing the indirect
limit increases the sun group's upper-right Y by .11510. Studio's
unlimited indirect experiment increases local beauty by only .04818
at 512 spp. The lower sensitivity is evidence to investigate indirect
transport, not an equal-spp comparison or proof that a specific path
is missing. Do not remove the clamp or brighten the lamp.

### Resident GPU results

RTX 4070 Ti, Release, same 512 spp 32x16 depth-5 resident benchmark and
stage timings as above. Prior 16x is archived, not interleaved. Three draws
per variant. Window (1440,0,480,270) RGB RMSE versus stored linear Cycles
1024 spp, window display MAE versus stored Standard OIDN Cycles 512 spp.
DXR / Vulkan pairs. Times exclude setup, readback, denoising and file I/O.

|mode|ms|window RMSE|window display MAE|
|---|---|---|---|
|prior 16x|5375.52 / 4249.29|.219731 / .219719|12.568 / 12.567|
|no indirect clamp|5588.98 / 4266.19|.311362 / .312005|13.347 / 13.340|
|fine normals|5318.51 / 4242.86|.219731 / .219720|12.568 / 12.567|
|fine + uniform cone|5295.27 / 4250.14|.219731 / .219720|12.568 / 12.568|
|fine + cone + strong|5284.83 / 4254.79|.223816 / .223805|12.653 / 12.650|
|fine + cone + tempered|5287.39 / 4254.31|.216217 / .216209|12.461 / 12.459|

Tempered reduces full-frame RMSE from .110237/.110226 to .109308/.109298,
but window mean Y drops from .53384 to .52818 vs .54196 reference.
Strong reaches .53889 yet increases error. Neither proposal becomes
default. On the small leather detail, vertical display difference changed
1.330/1.335 to 1.236/1.303 vs 1.057, MAE 1.914/1.850 to 1.839/1.855.
Keep packing optional. Material stage median 3404.40/2219.02 to
3341.11/2226.83 ms. No Vulkan speedup established. One seed and
different measurement blocks cannot establish sustained throughput.
Sub1 63cb3cd and issue heads #52/#22 unchanged. Source sweep stopped
at ingowald/optix7course master. No source revision advanced.

## Matched distant disk MIS and daylight pipeline constants

Run studio_lamp_energy.py SCENE --write-proposal sun-mis on a guided
export, or after tempered-sun. This encodes 1/8 in the fractional sun ID.
The independent projected-sun experiment uses 1/16 to replace sqrt(cos)
with cos in the primary bonus. Neither changes radiant power.

For a finite, designated analytic sun, test the BSDF direction against
the forward disk with a squared cross product before a visibility query.
Use the same shadow policy as NEE. For diffuse surfaces use the original
cosine draw before portal guiding. For GGX and Beckmann reuse the sampled
reflection. The light PDF is the full discrete probability divided by
the cone solid angle; compare it with the conditional BSDF PDF using
complementary power weights. No second contribution for delta sources,
other suns, fibers, transmission, interface blends, loss allocation plans
or temporal mixtures. This connects individual surface vertices to the
sun, not a bidirectional path tracer. Clamps remain biased: Studio limits
explicit and BSDF arrivals separately, and never treats the conditional
lamp class cap as a sampling PDF. The analytic CPU check covers unoccluded
Lambertian disks without clamping. See [Veach and Guibas](https://graphics.stanford.edu/papers/combine/)
and [Cycles forward distant MIS](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/integrator/shade_background.h#L108-L158).
Independent implementation, no external code imported.

Enable --daylight-pso in studio_visibility.py to specialize Vulkan
flags, sun and panel metadata at pipeline creation. RGB remains editable.
Rebuild the pipeline for other metadata changes. Use --executable-stats
in a separate uncached probe (not in timed draws). NVIDIA driver-reported
register counts for intersection/material/shadow: previous 96/128/78,
MIS dynamic 96/128/78, MIS specialized 96/123/70. Material binary
220672 -> 170880 bytes, shadow 62592 -> 36608. No inference of actual
warp occupancy or spill traffic from these counters.

Classroom, RTX 4070 Ti, Release, 1920x1080, depth 5, 512 spp,
32 x 16, median of three resident renders (ms); excludes shader creation,
loading, readback, OIDN and writing. DXR / Vulkan:

|configuration|total|Vulkan material|
|---|---|---|
|prior archived tempered|5287.39 / 4254.31|2226.83|
|tempered MIS before extra specialization|5414.69 / 4352.63|2322.23|
|final build tempered, MIS disabled|5401.79 / 4186.07|2161.40|
|final build tempered MIS|5433.56 / 4161.96|2142.03|
|projected primary plus tempered MIS|5395.54 / 4145.43|not selected|
|standard sun bonus and MIS|5420.95 / 4153.31|2135.07|

Projected primary reduced window Y .52818 -> .52748, so reject for
this objective. The MIS change alone barely moved mean Y. Draw blocks
were not interleaved, and the binary change is distinct from MIS cost.

At fixed tempered proposal Vulkan MIS went from 4352.63 to 4161.96 ms
with specialization. Vulkan and DXR differ by small finite precision
amounts. DXR saw no speedup. The standalone statistics probe used
--executable-stats separately from --stages.

Full HD Cycles 4.3 OptiX, tree off, no adaptive sampling, 512 spp
multilayer EXR (19.23 s render and write, not a resident comparison).
Window (1440,0,480,270) Y .542127. Standard view after common HDR color
OIDN for display MAE; RMSE measured on raw linear RGB against this EXR.

|proposal|window Y|window RMSE|window MAE|full RMSE|
|---|---|---|---|---|
|tempered no MIS|.528178/.528173|.217437/.217430|12.461/12.460|.109892/.109883|
|tempered MIS|.528179/.528173|.217437/.217430|12.461/12.459|.109893/.109883|
|standard MIS|.533839/.533833|.220924/.220914|12.569/12.567|.110816/.110806|

The improvement in mean comes from the proposal, not the additional
connection. It costs pixel accuracy. Keep both new proposal controls
opt-in. No scene-specific intensity, exposure or material adjustment.

### Path budget

The standalone Studio AOV pass rejects >64 spp. Used matching **48 spp**
depth 5 for the following diagnostic, not the 512 spp beauty render.
Cycles sums Diff/Gloss/Trans color times their direct or indirect passes.
Studio attributes secondary explicit lighting plus emission after two
or more scatters to indirect. Classification across glass can differ.
Mean Y over window / whole frame:

|mode|direct|indirect|camera emission|
|---|---|---|---|
|Cycles|.334430/.148858|.208198/.053202|0/.023665|
|DXR tempered MIS|.301396/.139066|.235450/.059217|0/.023626|
|Vulkan tempered MIS|.301414/.139054|.235446/.059207|0/.023626|
|DXR standard MIS|.301538/.139080|.240923/.059927|0/.023626|
|Vulkan standard MIS|.301547/.139067|.240936/.059917|0/.023626|

Cycles window indirect by first closure: .207899 diffuse, .000299
glossy, zero transmission. Standard MIS Studio indirect by terminal
emitter: .120171/.120163 analytic and .120753/.120774 emissive geometry.
These are different partitions. The aggregate mean hides cancellation.
For >=10 daylight lamps alpha slots 6..9 (zero-based) hold selected
sun direct/indirect Y and BSDF subsets. Whole image direct+indirect
BSDF subset .00000285/.00000280 vs .038732/.038728 total sun.
This cannot explain a percent-scale deficit on its own. One seed, no
claim of equal-time convergence. Issue heads #52 and sub1 #22 unchanged
at sub1 63cb3cd, source sweep blocked at ingowald/optix7course master.

## Partitioning emissive hits and restricting the portal proposal

Classroom, same export and camera as above, 1920 x 1080, depth 5,
RTX 4070 Ti. Independent implementation. Compared [Cycles path state](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/integrator/path_state.h#L96-L125)
and [Veach and Guibas](https://graphics.stanford.edu/papers/combine/).
Transparent traversal consumes no ordinary bounce. Real refraction does.
Studio samples an explicit lamp and separately continues a BSDF path.
Its portal is a direction proposal for that continuation, not a second
additive light. The ten lamp records do not sample the sky mesh as a
triangle light. No new general triangle-light NEE was added.

Three independent CMake switches, off by default. Rebuild the Studio
qualityglass and lightlayers variants for each backend.

* RT_STUDIO_EMISSION_AUDIT replaces solar alpha slots 6–9 with Y at mesh
  hits after one scatter (other, transmission), then two or more (same
  order). Only the last event is classified. Includes mapped glow.
  Requires at least ten lamps. Do not interpret as solar telemetry.
  Run python tools/studio_emission_audit.py scene.rt dxr --roi 1440 0 480 270
  and repeat with vulkan. Standalone layers here use 48 spp.
* RT_STUDIO_PRIMARY_PORTAL doubles the existing masked proposal probability
  up to 0.5 at the first vertex only, with the same mixture PDF for both
  draws. Subsequent diffuse directions use cosine. Full support does not
  make the clamped estimator invariant to the sampling distribution.
* RT_STUDIO_SUN_NEE_ONLY removes both the optional solar BSDF connection
  and the corresponding downweighting of the light draw. Used the standard
  sun ID without the MIS flag (1 instead of 1.125). No intensity changes.

Window Y, 48 spp, direct / indirect. Cycles .334430 / .208198.
Baseline DXR .301538 / .240923, Vulkan .301547 / .240936.
The subset ending immediately after transmission was zero direct and
.00003859 / .00003837 indirect (DXR / Vulkan). Even reassigning it all
would recover only 0.12% of the direct gap. Both switches together gave
.301290 / .207892 DXR and .301300 / .207876 Vulkan. Maximum full-frame
absolute Y residual against independent hit bins was below 7e-7 for
direct and 2.1e-7 for indirect. This checks accounting, not possible
duplicate physical emitters or paths common to both estimators.

512 spp (32 x 16), three resident draws per mode, same guided DXR and
oriented64 Vulkan layouts, Vulkan daylight PSO. Compare raw linear RGB
RMSE against the previous Cycles 512 EXR. MAE is after color-only HDR
OIDN and Blender Standard, 8-bit units. Each pair DXR / Vulkan.

|proposal|median GPU ms|full RMSE|window Y|full MAE|
|---|---|---|---|---|
|previous MIS|5420.95 / 4153.31|.110816 / .110806|.533839 / .533833|7.034 / 7.036|
|primary only|5408.16 / 4158.68|.108774 / .108766|.501574 / .501572|6.965 / 6.968|
|primary + sun NEE only|5273.10 / 4189.27|.108773 / .108765|.501573 / .501572|6.965 / 6.968|
|uniform proxy area, primary q x 1.5|5446.24 / 4147.67|.109464 / .109455|.508554 / .508555|7.013 / 7.016|

Rejected the uniform area test (48 spp direct .28923). A DXR early
cosine-band test returned identical images but took 5585 ms, also
discarded. The primary change reduces indirect excess and pixel error,
but worsens mean window Y against .542127. The direct deficit remains.
Keep opt-in, especially since Vulkan did not speed up reliably. Single
scene and seed, no equal-quality speed claim. No full test suite.
Issue heads #52 / sub1 #22 unchanged at 63cb3cd. Source sweep failed
on ingowald/optix7course master (422), no pointer advanced.

Restored the default shader binaries and repeated the baseline last.
Both PFMs matched their previous SHA256 hashes. Medians were 5542.16 /
4217.16 ms, showing drift larger than the Vulkan differences. The DXR
combination took 2.7% less time than the earlier baseline and 4.9% less
than the closing one. Shader variants compiled with the generated project
commands plus the listed defines. No new CMake configure was required
for those direct compiler invocations.

## Emissive triangle NEE and BSDF-hit MIS

Build Studio qualityglass and lightlayers with RT_STUDIO_MESH_NEE=ON.
Set RAY_STUDIO_MESH_NEE=1 for tools/render.py or Resident (native
RT_STUDIO_MESH_NEE=1). Off by default. Check the stage log for
mesh_nee_triangles. An earlier trial with an unforwarded environment
variable, then an overflowing table, produced identical images and did
not count as an active test. The final table selected 8 of 20,168
eligible Unlit triangles on each API (19.7837 square scene units).
The eight largest by area fit in 384 bytes of the reserved 16 KiB
Studio buffer. Upload pads to that capacity. Active analytic trees,
full fiber LUTs and insufficient space fall back to the prior estimator.
Rebuild on geometry changes. No dynamic refit or emissive atlas discovery.

The first diffuse vertex of a camera path draws an extra connection
on local sample indices divisible by four. Half-state, reflection bypass
and competing research routes do not use this experiment. The area CDF
selects one triangle shared by the light and BSDF estimators. Conditional
on that choice, sample area uniformly. Direction density is distance
squared divided by area times absolute light cosine. Both branches use
the same first-hit policy, including transparent emitter traversal.
The actual first Unlit surface supplies the radiance, possibly different
from the proposal triangle. Other hits are left to path continuation.
Use the masked portal PDF on both sides for masked proposals, otherwise
a cosine proxy for the partition. The continuation already carries its
own sampling weight. Reserve negative direction tags for the light weight
and apply its complement only to the next Unlit hit. No adjustment of
later scattering. Other samples use the full continuation estimator.
No claim of unbiasedness after per-sample limiting or at FP32 boundaries.

Independent implementation. Consulted [Veach and Guibas](https://graphics.stanford.edu/papers/combine/)
and [Cycles triangle sampling](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/light/triangle.h)
(Apache-2.0). No third-party source copied or run.

Classroom settings as above, primary portal ON, sun NEE only, no exposure
or scene-specific edits. RTX 4070 Ti. Release executables via MSBuild,
DXC and glslang using generated commands plus experimental defines.
512 spp (32 x 16), 1920 x 1080, depth 5, three resident draws per mode.
Median GPU ms excludes setup, OIDN and saving. Linear RGB RMSE against
the existing Cycles 512 EXR. Values DXR / Vulkan, one seed.

|trial|GPU ms|RMSE|
|---|---|---|
|initial OFF|5253.52 / 4179.87|.108773 / .108765|
|reuse continuation for area draw|5239.54 / 4183.48|.109859 / .109850|
|separate ray, summed density|5540.05 / 4347.25|.108637 / .108629|
|conditional every sample|5414.86 / 4234.15|.108713 / .108705|
|conditional quarter rate, matched masked PDF|5335.84 / 4062.40|.108751 / .108743|

Only the last candidate is retained. Matched 48 spp light-layer diagnostic
(the separate layer path caps at 64 spp), top-right 480 x 270 linear Y:

|source|direct|indirect|
|---|---|---|
|Cycles|.334430|.208198|
|DXR OFF / ON|.301290 / .301320|.207892 / .207839|
|Vulkan OFF / ON|.301300 / .301329|.207876 / .207814|

The first trial with a shared ray increased total window luminance but
reduced direct Y to .27987. Rejected. Final 512 spp window Y .501571 /
.501570 vs Cycles .542127. Display MAE (color-only OIDN, Standard)
6.963 / 6.966 vs 6.965 / 6.968 OFF. No meaningful recovery. Check
per-source visibility and throughput before assuming proposal choice
explains a difference in mean. No equal-quality speed claim.

Standalone wave_studio_tree tests passed (Clang C++20). No full suite.
Issues #52 and sub1 #22 unchanged. New sub1 commits 4fe8521 and d658bda
concern Jacobi rotations and cleanup, unrelated to the estimator.
Source sweep still blocked at ingowald/optix7course master (422).

Closing OFF rerun with the same final shaders, identical scene and only
the runtime switch changed, matched the initial OFF PFM hashes on both
APIs. DXR OFF 5267.60 ms vs ON 5335.84 (+1.30%). Vulkan OFF 4093.61 ms
vs ON 4062.40 (-0.76%). The shifts are smaller than the OFF run ranges.
No default adoption.
