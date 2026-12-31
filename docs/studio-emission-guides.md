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

## Local projected-size gate

Use --studio-local-emission-guides instead of --studio-emission-guides.
The sidecar marker is -1702. For distance d and RMS radius r, reject
d > 32r before normalizing. With incidence cosine c and cone half angle
theta use min(1/16, c sin²(theta)/2) instead of c/8. This is a heuristic
proposal probability. Visibility is still traced. The cosine fallback
and conditional density remain necessary. No additional GPU buffer.

Same scene, 12 spp and 256 spp reference. Run compare_emission_guides.py
with the multilayer Cycles EXR, three capture directories containing
aov_bounced.exr and indirect_emission.exr per backend, and --layer Completo.
Masks are common to all runs and use Cycles indirect luminance only.

|API|Proposal|Linear beauty RMSE|Indirect MAE|Indirect RMSE, brightest 10%|Indirect RMSE, rest|
|---|---|---:|---:|---:|---:|
|DXR|off|.0565764|.00532233|.165196|.026411|
|DXR|fixed|.0566075|.00533721|.166443|.026532|
|DXR|local|.0565776|.00532103|.165231|.026400|
|Vulkan|off|.0565211|.00531739|.164486|.023624|
|Vulkan|fixed|.0565527|.00533215|.165739|.023759|
|Vulkan|local|.0565229|.00531605|.164521|.023612|

Of 2910 additional nonzero DXR emission pixels under fixed guiding, only
480 were in the top decile. With local guiding these counts were 112 and
19. Relative to off, local slightly improves MAE but still increases
bright-region RMSE. One seed does not demonstrate a general improvement.
Keep both options experimental. A tiny distant cone can be very bright:
in the isolated normal-facing width .001 case, local reverted to cosine
sampling and lost the advantage of fixed guiding.

GPU dispatch times in milliseconds, three rotated rounds (off/fixed/local,
fixed/local/off, local/off/fixed) with alternating API order. The separate
Blender export reproduced the tested local metadata. Each final PFM
byte-matched its own quality capture. The scene export ran concurrently
during part of this timing run. Treat small differences as inconclusive.

|API|Off|Fixed|Local|
|---|---|---|---|
|DXR|95.848, 92.484, 93.196|97.556, 95.919, 98.828|92.316, 94.516, 93.282|
|Vulkan|112.669, 111.989, 110.408|113.669, 115.428, 113.810|122.483, 114.148, 109.622|

## Contribution-weighted diffuse proposals

Export with --studio --studio-contribution-guides. The -1703 record adds
area-weighted emission luminance and triangle area to the sphere proxy.
17 lamps leave room for five groups (seven with the old local layout).
Select one group uniformly. On the first diffuse continuation estimate
s = Y(albedo) max(0,N.L) Y(emission) min(sin²(cone),area/(pi distance²)).
For eligible cones multiply by visibility and use 0.125 s/(s+0.005) as
the mixture probability. Evaluate the conditional mixture PDF and trace the
actual ray. This Lambertian proxy does not model glossy lobes or prove visibility.

For each pixel recover the selected group at the next hit from the same seed.
A nearer blocker lowers confidence, an emissive hit inside the projected
depth interval raises it. Two bits per group in the spare history component
encode unknown, blocked, repeatedly blocked and visible (0.5/0.2/0.05/1).
No cross-frame persistence or extra buffer. Albedo guide variants opt out.
A proxy can contain unrelated geometry. Only proposal probabilities change.
Related ideas from [product guiding](https://doi.org/10.1111/cgf.14051)
and [visibility caching](https://iliyan.com/publications/VisibilityCaching/VisibilityCaching_EG2013.pdf)
informed the experiment. No LTC fit or cached shadow substitution.

Junkshop 17 lights, native hair, 1920x1080, Release RTX 4070 Ti 621.47,
tools/render.py --spp 12 --depth 4 --fiber-blas oriented64 --fiber-shadow auto.
Same seed, Cycles OptiX 256 spp reference as above. Three rotated runs,
GPU dispatch/workload ms excluding startup, display and saving. Last timed
PFMs matched the corresponding comparison captures byte for byte.

|API / mode|GPU ms in run order|median|linear beauty RMSE|display MAE /255|mean indirect Y|
|---|---|---:|---:|---:|---:|
|DXR off|89.288,160.906,86.941|89.288|.0565764|8.47148|.0049230|
|DXR local|91.132,147.382,87.186|91.132|.0565776|8.47122|.0049228|
|DXR contribution|89.311,90.339,90.644|90.339|.0565850|8.47140|.0049240|
|Vulkan off|105.776,106.811,107.326|106.811|.0565211|8.47198|.0049181|
|Vulkan local|105.593,107.438,110.530|107.438|.0565229|8.47171|.0049179|
|Vulkan contribution|106.730,106.681,105.235|106.681|.0565299|8.47190|.0049191|

Cycles indirect Y .00536363. Indirect-emission pixels increased by 32 on
each API versus off. Indirect RGB RMSE over the brightest Cycles indirect
decile rose from .165196 to .165204 and .164486 to .164494 respectively.
Compiling WF_EMISSION_NO_HISTORY with identical groups changed 117491 /
117392 pixels versus contribution, mean absolute RGB difference about
2.03e-7 each. This checks feedback activity, not a variance reduction.
CPU check_emission_guide.py passed. Single seed and DXR timing spikes
preclude a reliable speed or convergence claim. Keep both opt-in.
Sub1 a2a05462 and latest issues #22 there and #138 here reviewed for
scope. No geometry or pixel-distribution model imported in this test.

## Two distinct group candidates

Compile both Wavefront variants with WF_EMISSION_PAIR=1 and use the same
--studio-contribution-guides export. Starting with a uniform group, draw
a random nonzero cyclic offset. Choose between the pair by area times
mean radiance times visibility confidence. Selection and feedback replay
the same draws, reserving draw two for the cone/cosine choice. No new rays
or history storage. With five groups this scores two instead of five
candidate powers compared with a full scan, but costs more than uniform.
A dominant source can be considered at most 2/5 of the time.

Related reading [Talbot 2005](https://scholarsarchive.byu.edu/etd/663/).
This is conditional proposal selection, not a full RIS light estimator.
Each group gives a full-support diffuse mixture. Integrating f/p_g over
p_g gives the same integral for every g, so averaging over g needs no
additional inverse group probability. The discrete CPU oracle checks
counts 2 through 8. It does not prove shader floating-point equivalence.

Same conditions as above, order off/on/on/off/off/on, re-run on a second
drive after a failed output write. No failed jobs in the timing set.

|API / mode|GPU ms|linear RMSE|display MAE|upper indirect RMSE|
|---|---|---:|---:|---:|
|DXR off|88.506,146.850,90.149|.0565764|8.47148|.165196|
|DXR pair|92.870,88.626,92.360|.0565757|8.47165|.165202|
|Vulkan off|105.841,109.303,108.591|.0565211|8.47198|.164486|
|Vulkan pair|106.223,107.885,106.549|.0565206|8.47218|.164493|

Vulkan reverse-order follow-up (on/off/off/on/off/on/on/off) gave off
107.219,107.623,109.614,106.839 and on 109.242,108.219,109.701,107.015 ms.
Combined seven-run medians 107.623 vs 107.885 ms. First apparent gain
did not replicate. Final timed outputs matched quality captures byte for
byte. Neither backend enabled by default. One seed, no convergence claim.

## Precomputed power selection

Export --studio --studio-power-guides (marker -1704). Build an alias
table from area times centroid luminance. A single uniform draw supplies
both column and cutoff test. Replay that selection for feedback. Visibility
history and Lambertian response still control the conditional mixture.
No per-pixel scan. The low 12 bits of the proxy area store a 9-bit cutoff
and 3-bit alternate, with no change to geometry, true light data or PDF
evaluation. For positive normal FP32 areas the removed fraction is below
2^-11. The cutoff rounding alone contributes at most 0.5/511 absolute
probability error per group under continuous uniform sampling. This does
not bound final picture error or finite PRNG effects. CPU test covers
1..8 groups, extreme weights, packing and conditional integration.

Same Junkshop settings. Repacked the existing five groups from their
exported mean radiances and areas, keeping native.rt contents and 17
lights unchanged. Largest power share 34.25%, below the pair inclusion
ceiling of 40%. This scene does not establish a benefit for dominant
emitters above that ceiling. Timings in ms, off/on/on/off/on/off/off/on.

|API / mode|GPU times|median|linear beauty RMSE|display MAE|indirect RMSE|bright decile indirect RMSE|
|---|---|---:|---:|---:|---:|---:|
|DXR off|87.038,88.246,91.451,90.163|89.205|.0565764|8.47148|.0579374|.1651956|
|DXR power|90.883,91.593,144.856,88.525|91.238|.0565766|8.47138|.0579224|.1652056|
|Vulkan off|129.021,107.862,105.002,106.522|107.192|.0565211|8.47198|.0566379|.1644856|
|Vulkan power|107.031,110.503,106.573,107.033|107.032|.0565215|8.47188|.0566226|.1644961|

Final timed images matched the quality captures exactly. No reliable win:
small indirect improvements do not extend to bright pixels, and Vulkan
timing differences are smaller than run variability. Keep opt-in on both.
No new sub1 or issue changes relative to the preceding experiment.

## Receiver-conditioned proposals and the last scattering event

Configure the qualityglass / lightlayers builds with RT_RECEIVER_GUIDE
0 (default), 1 (position), 2 (also local spatial history), 3 (also
GGX). Export with --studio --studio-receiver-guides. Marker -1705
uses the same 5 groups as -1703. GPU tests reused the original export
with only this marker changed. Use a separate build for each experiment.
RT_TERMINAL_EMISSION=ON independently reserves the final Studio vertex
for emitter hits and misses. Request depth 5 to keep four NEE vertices.
At unchanged depth the switch would remove one NEE event. Neither
option changes default builds.

The first non-delta camera surface scores all proxies by solid angle,
emitted radiance and directional response, then streams one selection.
The conditional cone/cosine or cone/VNDF mixture retains the original
lobe at probability >= 15/16. Re-evaluate the actual direction, including
the GGX reflection PDF and masking, before continuing. No guide for
very smooth specular, transmission, hair or deeper vertices. This is
emissive texture guiding, not a replacement for the 17-lamp light tree.

One 24-bit record per pixel in spare indirect alpha holds a 20-bit
world position hash (1/8 scene-unit cells), 3-bit group and visibility.
The primary shader tries the prior pixel record then a hash-selected
peer in the aligned eight-pixel block. A ray origin tag transports the
group ID. Only the second shade writes feedback into its own pixel.
No cross-frame cache. Hash collisions, nearby surfaces, motion blur and
proxy overlap can change selection, never bypass actual visibility.
No separate GPU allocation. Single-pixel history and peer sharing are
measured together. No full-screen hash lookup or glossy caustic claim.

Related concepts: [spatial directional guiding](https://studios.disneyresearch.com/2017/06/19/practical-path-guiding-for-efficient-light-transport-simulation/)
and [product guiding](https://doi.org/10.1111/cgf.14051). Independent
implementation without imported code, SD trees or LTC fits. Checked
[Cycles integrator depth](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/scene/integrator.cpp)
and [path termination](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/integrator/path_state.h).
A shared numeric depth alone does not establish equivalent light paths.

### Junkshop, same optics and 256 spp reference as above

RTX 4070 Ti, Release, 1920x1080, 12 spp seed 42. Columns DXR / Vulkan.
One GPU capture per ablation, no startup, OCIO or saving. Times noisy.

|Variant|ms|linear RGB RMSE|bright decile indirect RMSE|
|---|---|---|---|
|Original|see repeats|.0565764 / .0565211|.165196 / .164486|
|Position|96.15 / 110.15|.0565739 / .0565187|.165180 / .164471|
|+ history|91.21 / 108.56|.0565723 / .0565171|.165179 / .164471|
|+ glossy|88.95 / 110.30|.0565715 / .0565162|.165179 / .164471|
|Extra terminal only|98.02 / 116.51|.0561619 / .0561062|.163997 / .163281|
|All + terminal|100.97 / 116.18|.0561569 / .0561013|.163980 / .163266|

Original repeats 90.080,91.257,149.082 / 111.170,111.817,109.261 ms.
Combined including capture 100.970,97.648,94.891 / 116.182,115.807,113.809.
Final timed PFMs byte matched quality captures. Additional ABBA without
terminal in the guide-enabled shader (off/on/on/off) 96.934,90.492,
88.822,92.595 / 109.685,109.641,137.529,116.129 ms. No robust speed
claim. Keep terminal as a quality option on both, guiding experimental.

Direct Y unchanged .044940 vs Cycles .045202. Indirect .004923 /
.004918 vs .005364. Guiding alone .004922 / .004917. Reserving the
extra hit without another explicit-light sample .005049 / .005045.
DXR indirect emission rose from .000492 to .000618, explicit bounced
unchanged .004432. Combined .005048 / .005044. Display MAE 8.47148 /
8.47198 to 8.41721 / 8.41763. This is extra work at fixed spp.
Adding an entire fifth vertex instead gave .005232 DXR, including an
extra NEE term, not the same transport budget. A 48 requested spp
adaptive DXR check at original depth gave .004787. No convergence claim.

Run indirect_energy_budget.py passes.exr --layer Completo OFF/dxr ON/dxr
on transport folders. The brightest reference 1% account for .00011683
of .00012543 recovered DXR mean Y. Signed contributions to remaining
error by reference percentile are +.00031845 (bottom 90%), -.00018308
(90-99), -.00045054 (top 1%). A global boost would worsen the first.
Reference-selected masks can favor peaks in a noisy reference. Residual
material, sampling and AOV differences remain unresolved. No global gain.
CPU mixture checks and both shader builds passed, no full regression suite.
Sub1 a2a05462 and latest issues #22 there and #138 here unchanged.

## Selective last intersection

Use the receiver export and build above, RT_RECEIVER_GUIDE=3,
RT_TERMINAL_EMISSION=ON, depth 5. RT_TERMINAL_SELECT accepts 0 (full
reference), 1 (wide proxy) and 2 (tight proxy). Unmarked files keep all
terminal rays. Only a surviving kind-0 continuation at the penultimate
vertex is considered. Glass and other delta continuations keep full support.
An outgoing ray passing within 1.5 or 1 RMS radii of any emitter centroid
keeps probability one. Outside, use clamp(2 max(beta),.25,1) or
clamp(max(beta),.125,1), respectively. Mode 2 also skips subsequent
BSDF work on ordinary terminal hits after emission. No earlier contribution
is reweighted. With an independent Bernoulli draw the conditional mean
of a retained contribution divided by survival probability equals the
full contribution. This is a Monte Carlo argument, not a geometric proof
of occlusion or a bitwise guarantee. The radius proxy can miss emitters.
Related reading [ADRRS](https://cgg.mff.cuni.cz/~jirka/papers/2016/adrrs/index.htm)
and [EARS](https://graphics.cg.uni-saarland.de/publications/rath-sig2022.html).
Independent heuristic, no learned adjoint or online variance optimization.

Same RTX 4070 Ti, 1920x1080, 12 spp seed 42, 17 lamps, same 256 spp
reference, native hair, OCIO and render options. Counter-only build
RT_TERMINAL_AUDIT=ON reuses indirect RGB for offered / sampled / retained
counts in a separate beauty PFM run. Use terminal_budget.py counts FILM.
Do not use this diagnostic for timing, quality, denoising or layer export.

|Backend / mode|Offered|Subject to roulette|Traced|Saved|Linear RMSE vs Cycles|Largest absolute film channel change vs full|
|---|---:|---:|---:|---:|---:|---:|
|DXR wide|477180|80286|421314|11.71%|.056156933|.002075|
|DXR tight|477180|156099|345431|27.61%|.056156944|.009475|
|Vulkan wide|477126|80167|421304|11.70%|.056101343|.002075|
|Vulkan tight|477126|155920|345565|27.57%|.056101359|.014129|

These are terminal queue counts only. Full RMSE .056156932 / .056101342.
Tight changed 1934 / 1940 of 2073600 pixels, one Vulkan pixel exceeded
.01. Display MAE changed from 8.41721 / 8.41763 to 8.41723 / 8.41765.
No convergence claim for other seeds, view changes or support misses.

### Signed indirect budget

Blender 4.3 OptiX, same 256 spp, depth 3 passes. In copies of the source
blend set POINT energies to zero, then independently all lamp energies to
zero. World strength zero. Keep all textures, frame and post settings.
For Studio wide set RGB power fields of POINT records to zero in a copy
of the WFL, preserving all slots and proxy data. Compare bounced layers.
Run terminal_budget.py partition FULL.exr AREA.exr DARK.exr STUDIO_FULL
STUDIO_AREA --layer Completo. The indirect split is estimated by subtraction
of separate captures, so sampling differences and pass semantics matter.

|Mean linear Y|Emissive transport|Area lamps|Point lamps|
|---|---:|---:|---:|
|Cycles|.000613777|.002826766|.001923087|
|DXR|.000617662|.002634041|.001796747|
|Vulkan|.000618963|.002635665|.001789280|

Both lamp families are low by roughly 7%. Emissive transport is slightly
higher. This localizes the residual, but does not prove a lamp intensity
error. Investigate common BSDF/visibility and path-length terms before
changing light units. No per-scene gain. Sub1 a2a05462 and latest issues
22 there and 138 here unchanged.

### Timing and decision

GPU dispatch/workload ms, not startup or saving. Same builds and scene
as above. Rotated order 012120201 followed by 20020220, reversing API
order each pass. All measured trials below retained, including stalls.
The initial quality renders are separate (tight DXR 346.167 ms and
Vulkan 113.237 ms), not a first-frame speed guarantee. Final timed films
were byte-identical to their respective quality captures.

|API / mode|ms in trial order|median|
|---|---|---:|
|DXR full|162.591,95.893,97.673,99.707,98.877,145.699,153.049|99.707|
|DXR wide|95.220,97.230,97.352|97.230|
|DXR tight|97.407,97.668,94.862,99.064,96.653,97.494,139.170|97.494|
|Vulkan full|115.859,115.226,117.419,140.697,113.749,118.546,114.119|115.859|
|Vulkan wide|116.940,112.766,120.947|116.940|
|Vulkan tight|112.850,113.441,115.310,114.202,113.135,112.995,113.187|113.187|

RT_TERMINAL_SELECT=AUTO uses tight selection on Vulkan in the opt-in
terminal + receiver level 3 profile. Set 0 for full evaluation. The
regular build stays unchanged. DXR remains full under AUTO due to spikes
and near-overlap in the first three trials. No cross-scene speed claim.

## Early continuation costs and reflection visibility

Junkshop, 17 lights, hair oriented64, auto fiber shadow, RTX 4070 Ti
621.47 Release, 1920x1080, 12 spp seed 42, Studio depth 5 with four
lighting vertices and a terminal emission query. Receiver guide 3,
terminal emission on and selection AUTO (DXR full, Vulkan tight).
Compare against the same undenoised Cycles OptiX 256 spp depth 3 reference
and Blender Filmic Medium High Contrast view with curves as above.

Enable RT_STUDIO_REFLECTION_BYPASS only for exports where the mapped
glass marker means transparent on reflection AND shadow rays. The exporter
recognizes this Light Path combination but previously only shadows bypassed
the pane. This approximation traverses up to eight panes for non-delta
secondary paths. It can include transmitted fibers and misses delta
reflections. It is not a general Blender ray-type classifier.

Collect --studio-timings logs on the baseline, then run
python experiments/renderer-performance/suffix_profile.py dxr LOG
(or vulkan). Pass the printed option to CMake. The test used one GPU
profile per API in ms (32.1044/28.8195/17.6323/11.5087/3.34746 and
33.0626/35.4263/21.8675/13.5178/3.26554), RT_DXR_SUFFIX_COST=656,348
and RT_VULKAN_SUFFIX_COST=691,361. Reprofile after changing workloads.
Following the cost/variance question in [EARS](https://graphics.cg.uni-saarland.de/papers/rath-2022-ears.pdf),
use remaining dispatch shares as offline proxies, not marginal ray costs.
After four samples use existing weighted RGB channel variances (no cross
terms) to protect noisy pixels at vertices 0 and 1. Apply reciprocal
survival weighting after direct lighting. This heuristic does not estimate
conditional suffix moments or implement EARS splitting.

Rotated baseline / glass / glass plus selection, three fresh runs each.
GPU dispatch/workload medians exclude AS builds, startup, output and profiling.

| API | baseline ms | glass ms | both ms (range) | linear RGB RMSE before/after | display MAE before/after |
|---|---:|---:|---:|---:|---:|
| DXR |97.870|102.204|145.551 (98.699-167.347)|0.056157 / 0.056152|8.417 / 8.410|
| Vulkan |113.188|115.131|111.909 (111.790-115.654)|0.056101 / 0.056096|8.418 / 8.410|

Last timed base and combined PFM hashes matched the respective quality
runs. DXR baseline ranged 92.802-142.614 ms. Keep both flags opt-in.
Vulkan's 1.13% median gain overlaps timing variation. These are equal
spp comparisons, not matched error or proof of variance reduction.

Mean indirect Y from lamp ablations and emission classification:

| Source | Cycles | DXR combined | Vulkan combined |
|---|---:|---:|---:|
| area |.00282677|.00266714|.00266852|
| point |.00192309|.00181587|.00180873|
| emission |.00061378|.00058380|.00058466|
| total |.00536363|.00506681|.00506190|

DXR glass alone raised explicit bounced light from .00443079 to
.00448347 but indirect emission fell from .00061767 to .00058380.
Check classification as total other rose from .00061508 to .00066023.
Increasing the secondary shadow offset tenfold changed Y by under
0.000001 and disabling previous continuation roulette gave .00504649
vs .00504845. Neither explains the shared deficit. Vulkan started at
.00504384. The remaining 5.5-5.6% gap needs matched material-lobe and
bounce comparisons. No exposure compensation. Source checks unchanged
during experiment (issue 138 and sub1 issue 22, main a2a05462).
No unreviewed upstream revision promoted.

## Transmission and depth-cap audit

Same hardware, view, hair, lighting, sample count and terminal settings as
the preceding early-continuation experiment. OptiX Cycles 4.3 at 256 spp
with maximum bounces 1, 2, 3 versus Studio 12 spp depth 3, 4, 5. Use
blender_reference.py with --passes --samples 256 --depth N, and
compare_depth_caps.py --layer Completo --step C1.exr A3 --step C2.exr A4
--step C3.exr A5 with corresponding Studio transport directories (dxr
and vulkan subdirectories). Differences are signed differences of depth
caps, not individual path events. Cycles direct Y stayed .04520230.

The Cycles reference increments for the second and third caps are
.00102408 and .00035147. The TransCol times TransInd contributions
grow by .00075332 and .00031095 respectively. Group pixels by their
largest Cycles indirect lobe. At depth 3 DXR errors integrated over
the full frame from diffuse, glossy and transmission regions were
+.00015449, +.00002158 and -.00047289. The mean hid cancellation.
These masks do not identify individual Studio lobes.

Two omissions were found. Studio dropped image-driven Principled
Transmission Weight and never sampled explicit lamps on rough glass.
Enable RT_STUDIO_TRANSMISSION with --studio --studio-transmission on
blender_geometry.py. **Pair the export with the corresponding shaders**.
This experimental format reuses the emission tile for weight, IOR and
a marker, with a second marker in the F0 tile. Legacy readers would see
false emission. Use only non-emissive non-SSS materials with supported
image or constant-factor Invert over active UVs, IOR up to 3 and F0 below
.49. Avoid colliding legacy high-F0 materials with saturated blue emission.
In this test unchanged atlas bytes identified the old textures, and only
two new tiles differed. Geometry and WFL were reused. No name-based tuning.

RT_STUDIO_CYCLES_GLASS uses the height-correlated Smith ratio
(1+LambdaV)/(1+LambdaV+LambdaL) and cancels the shared transmission
Jacobian in the sampled weight. See [Heitz](https://jcgt.org/published/0003/02/03/)
and the [Cycles microfacet implementation](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/closure/bsdf_microfacet.h).
No external code imported. On its own this only raised DXR indirect by
.00000032. RT_STUDIO_GLASS_NEE adds four stratified lamp proposals and
one shadow query for rough glass (alpha above .01). It uses a biased
density-ratio filter because these lamps have no complementary geometry
hit estimator. Reservoir selection compensates the visibility subsampling,
not the density filter. Thin interfaces, caustics, smooth glass and
overlapping media are not solved.

| Variant | DXR indirect Y | VK indirect Y | DXR/VK linear RMSE |
|---|---:|---:|---:|
| Previous adaptive + bypass |.00506681|.00506190|.056152 / .056096|
| + correlated glass + transmission images |.00488447|.00487969|.050138 / .050075|
| + single unfiltered glass proposal |.00656559|.00658544|.278419 / .284351|
| + single filtered instead |.00505683|.00505424|.049518 / .04945|
| + four filtered instead |.00515694|.00515217|.049282 / .049219|

With four proposals, display MAE fell from 8.410/8.410 to 7.987/7.987.
Transmission-region error fell to -.00032347/-.00032210. Direct Y
regressed from .044940 to .043400, so keep this a quality experiment.
The remaining deficit cannot be attributed solely to the glass model.

Fresh processes, three dispatch/workload samples per setting, ON then OFF
for the measured suffix costs, all four proposals enabled. No outliers
discarded. GPU timings exclude AS and startup.

| API | ON ms | OFF ms | ON/OFF last-run linear RMSE |
|---|---|---|---|
| DXR |99.997,100.295,163.549|104.355,101.913,166.756|.04928215/.04928295|
| Vulkan |152.874,115.460,118.981|116.909,119.940,117.409|.04921939/.04922004|

Skip RGB variance fetches when the existing keep probability already
falls below the floor. In isolation with correlated glass only, the
before/after medians were 97.287/102.808 DXR and 112.487/112.298 Vulkan,
so no isolated speedup claim. DXR repeated ON images had mean absolute
linear difference .00000359 and peak .04413, Vulkan was identical.
The old DXR stall is intermittent, not explained by the selector alone.
No default promotion. Issue 138 and sub1 issue 22 unchanged, sub1
a2a05462 still ahead of the reviewed revision.

| Cap | Cycles Y | DXR before / after | Vulkan before / after |
|---|---:|---:|---:|
| 1 |.00398808|.00398541 / .00395783|.00398164 / .00395378|
| 2 |.00501216|.00481897 / .00486188|.00481298 / .00485512|
| 3 |.00536363|.00506681 / .00515694|.00506190 / .00515217|

## Complementary glass sampling

Enable RT_STUDIO_GLASS_MIS with RT_STUDIO_CYCLES_GLASS, keeping the
transmission and adaptive settings from the depth audit. This enables
glass NEE. OFF here means the previous filtered four-candidate NEE.
Based on the [balance heuristic](https://graphics.stanford.edu/courses/cs348b-03/papers/veach-chapter9.pdf).
No external code imported. Reuse the existing VNDF direction and test
each analytic lamp. No second VNDF sample, but an O(lamp count) loop
and potentially several extra visibility queries. With N lamps and
conditional directional density pL, use r=N*pB/pL, weights 4/(4+r)
and r/(4+r). The disk inverse density is pi*radius^2 times the old
geometry factor. Delta points use light sampling alone. Same roughness
cutoff and disk approximation as before. check_glass_mis.py verifies
scalar measures, not end-to-end unbiasedness or GPU precision.

Same Junkshop 17 lights, RTX 4070 Ti 621.47, Release, 1080p 12 spp
depth 5 seed 42 vs undenoised Cycles 4.3 OptiX 256 spp depth 3.
Three fresh GPU dispatch/workload timings per setting, ON then OFF.
No startup, AS build, output or AOV cost in timings.

| API | OFF ms | ON ms | HDR RMSE OFF / ON | display MAE OFF / ON |
|---|---|---|---|---|
|DXR|98.292,101.357,102.477|178.321,101.695,102.283|.049282 / .049272|7.987 / 7.913|
|Vulkan|116.261,127.443,116.431|117.785,119.138,121.962|.049219 / .049204|7.987 / 7.913|

Against .00536363 reference indirect Y, DXR rose from .00515694 to
.00578730 and Vulkan from .00515217 to .00578596. DXR transmission
region error reversed from -.00032347 to +.00029553. Direct means
.043495/.043497 remain below .045202. Last timed DXR ON differed
from the quality run by .00000359 mean absolute linear RGB, peak .04413.
Medians worsened and energy overshot. Keep disabled on both APIs.
A single seed does not establish convergence. Issues 138 and sub1 22
unchanged, sub1 main a2a05462, no upstream revision adopted.

## Glass path tags and lamp intersection bounds

Same Junkshop 17-lamp export, native hair and adaptive suffix profiles
as the previous MIS run. Release RTX 4070 Ti 621.47. Same 1920x1080
Filmic view, seed 42, Studio depth 5 versus 256 spp Cycles OptiX depth
3. Rendered both 12 and 48 spp, no denoising. GPU dispatch/workload
timings exclude startup, acceleration builds, AOV capture and saving.

Checked the [Cycles 4.3 exporter](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/blender/light.cpp),
[point shader](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/light/point.h),
[power normalization](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/scene/light.cpp)
and [Principled closure](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/svm/closure.h)
as references. No external code copied. The eight point lamps all had
soft falloff and radius 1. This selects a receiver-facing disk. For
normalized power P, radiance is P/(4 pi^2 R^2), matching Studio flux
P/(4 pi) times 1/(pi R^2). A zero-radius source uses radiant intensity.
RT_STUDIO_GLASS_DISK samples uniform disk area for rough-glass MIS
instead of projected solid angle. The inverse directional density
is pi R^2 d/t^3 for axial distance d and ray distance t. Changing
density alone does not change the intended radiance. Spherical lamps
with soft falloff disabled were not tested.

There were no connected Volume inputs on the inspected transmission
materials. No invented Beer absorption. RT_STUDIO_GLASS_TINT applies
sqrt(base color) on transmission at each mapped Principled interface
and unity on reflection. Two transmissions therefore give base color.
RT_STUDIO_GLASS_PATH_TYPE with RT_STUDIO_REFLECTION_BYPASS distinguishes
delta reflection (including TIR) from refraction using an existing
exactly representable ray flag. This restores the reflection-transparent
branch at a subsequent pane. It retains the previous eight-layer
bypass limit, shared mapped-glass marker and finite path budget.

RT_STUDIO_GLASS_BVH uses one previously spare float per child in the
existing light tree, with a new snapshot key. The old importance
radius did not bound a long skew light. Bound each descendant by its
center distance plus disk radius or half the sum of both edge lengths.
Use bit sets for pending nodes and candidate lamps, preserving the order
of exact tests. Linear fallback outside 2-32 lamps or without a tree.
Tangency padding is an FP32 precaution, not a formal precision proof.
C++ tree tests include skew quads and disks with both subtree orders.
The 12 and 48 spp BVH-only images matched linear search on each API.

| 48 spp configuration | DXR indirect Y | Vulkan indirect Y | DXR / VK linear RMSE |
|---|---:|---:|---:|
| MIS |.00564926|.00565218|.037998 / .037996|
| + BVH |.00564926|.00565218|.037998 / .037996|
| + uniform disk and tint |.00568752|.00569006|.037912 / .037908|
| + reflection tag |.00551456|.00551883|.037575 / .037580|

Reference indirect .00536363. The tag accounts for the net reduction.
Disk and tint together worsened the indirect mean despite a small RMSE
gain. Direct .043022/.043023 remains below reference .045202.
Full display MAE went from 6.858/6.858 to 6.833/6.833. At 12 spp the
linear RMSE changed from .049272/.049204 to .048933/.048860 and display
MAE from 7.913/7.913 to 7.891/7.890. These comparisons use one seed.

Isolated reflection tags (no disk, tint or BVH change) gave indirect
.00547577/.00548045, +2.09%/+2.18%. Adopt this only within the existing
opt-in reflection bypass. Set RT_STUDIO_GLASS_PATH_TYPE=OFF to reproduce
old behavior. RMSE at 12 spp .048990/.048917, 48 spp .037661/.037666.
Display MAE 7.895/7.894 and 6.840/6.840. This selection favors indirect
energy agreement over the small extra RMSE improvement in the full stack.

| Mode | DXR 12 ms | VK 12 ms | DXR 48 ms | VK 48 ms |
|---|---:|---:|---|---|
| Linear MIS |101.932|117.930|420.922,375.863,367.118|472.213,420.349,417.730|
| BVH only |104.310|115.045|370.242,377.297,369.071|424.461,422.617,455.794|
| BVH + disk + tint |unmeasured|unmeasured|377.049|420.881|
| All four |104.586|117.323|379.686,379.830,415.536|422.766,420.005,451.204|
| Selected tags only |108.525|117.277|371.593|410.554|

One capture plus two repeat launches for the three repeated 48 spp
configurations. Others single observations. DXR BVH median fell 1.50%
but ranges overlap and 12 spp regressed. VK 48 spp median rose 0.98%.
No general speedup established. Keep BVH, disk and tint optional.
Host executables rebuilt with MSBuild, selected variants compiled via
the generated DXC/glslang commands. Tested tree coverage in default and
BFS order and scalar glass measures. No full suite. Issues 138 and sub1
22 unchanged, sub1 a2a05462 not promoted.

Follow-up: [per-lamp attribution, texture filtering and GGX continuation](studio-lamp-attribution.md).
