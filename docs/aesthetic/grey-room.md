# The Grey & White Room

[Wig42, The Grey & White Room](http://www.blendswap.com/blends/view/75795),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Mitsuba export
from [Benedikt Bitterli](https://benedikt-bitterli.me/resources/).
[Download living-room.zip](https://benedikt-bitterli.me/resources/mitsuba/living-room.zip)
and keep it outside version control. Changes include approximate materials,
leaf geometry, HDR display processing and denoising. Retain this credit
when sharing the renders. This is a scene-specific experiment.

Use Python with NumPy, Pillow, OpenCV with EXR support, OpenColorIO 2.6
and a fresh output directory. The archive hash is checked before extraction.

~~~powershell
python experiments/aesthetic/grey_room.py --archive out/grey-room/living-room.zip --output out/grey-compare --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe
~~~

Both images use the supplied camera and HDR sky, 1920×1080, 1024 spp,
seed 42, depth 10, environment NEE, roulette from depth 4, compact mesh,
no counters, OIDN 2.5.1 CPU, linear exposure 1.5 and ACES 2 SDR.
The left image in comparison.png and details.png is the baseline for each run.
Separate before.png and after.png preserve full resolution.

## Window and cutout comparison (--legacy)

Append --legacy to the command above to reproduce the initial experiment.

- Only the four leaf meshes use the source opacity mask. Flip OBJ V to
  match image rows, subdivide three times, interpolate positions, UVs and
  normals at the 0.5 contour and use tinted varnish as a waxy surface
  approximation. This cutout works in reflections and shadows. It misses
  sub-grid details and does not simulate leaf transmission.
- After denoising, map linear luminance Y above 0.95 to
  0.95 + 0.45 log(1 + (Y − 0.95)/0.45). Scale RGB together before ACES.
  This affects all highlights including the floor. The sky comes from
  the original EXR. Already clipped SDR inputs cannot recover it.

Release DXR, RTX 4070 Ti, baseline executable from 62382af. The before
PNG matched the previous conversion byte for byte. Pixels with all three
8-bit channels at least 250 fell from 87,925 to 0. With only leaf changes
the count was 87,910. Exact white went from 41 pixels to 0. Finite PFM
values in both runs. Leaf triangles rose from 3,264 to 233,920. Dispatch
was 5694 vs 5928 ms in one pair, excluding preparation and postprocessing.
No CPU renderer or Mitsuba reference comparison.

## Upholstery, satin wood and leaf transmission (default comparison)

The default run now compares the previous window/foliage result against
three material changes. Both use the same cutouts and HDR shoulder.
The original sofa has largely collapsed texture coordinates. Use dominant
plane projections in metres, a periodic dyed weave, felt-walk transport
(900/1500 µm) and frame following. Projection seams and the assumed yarn
pitch are approximations. Floor and table use satin-wood on varnish.
Green and red reflectance drive roughness, so bright polished regions
reflect more sharply than dark pores. This is a proxy for a roughness map.

Use surface-detail LeavesBSDF thin-leaf on a varnish material. A single
random draw chooses diffuse transmission (28%, RGB multiplier .82/.96/.55)
or coated reflection (72%). No ray split. The transmitted lobe uses a
cosine proposal. This is an artistic thin-sheet approximation without
thickness, refraction, or partial shadow transparency. Do not interpret
the mixture probability as measured leaf transmittance.

Run python experiments/aesthetic/test_grey_materials.py with the CPU
and DXR executables. A backlit 24×24 patch at 256 spp gives green means
0.438 and 0.440 respectively, versus zero for opaque varnish. Keeping
the reflected VNDF mixture on CPU incorrectly produced 0.475. The
regression compares channels across both backends within 3%.

RTX 4070 Ti Release, same 1920×1080 settings as above. The baseline PNG
matched the previous after.png byte for byte. Both PFM images were finite.
Dispatch in one pair took 5959 vs 6450 ms. The detail rows show sofa,
wood, and foliage. No isolated timing per effect or Mitsuba comparison.

## Additive transport layers

Use tools/transport_aov.py with a fresh directory and a deterministic RGB
renderer command. The literal {output} argument names the PFM destination.
Requires NumPy and Pillow, plus OpenEXR 3.5 for --exr.

```
python tools/transport_aov.py --exr --exposure 1.5 out/layers build-hybrid-preview-dxr/Release/rt_dxr.exe out/grey-weave/living-room/after.rt "{output}" 1024 42 10 --compact-mesh --env-nee --rr-depth 4 --no-stats
python tools/transport_aov.py out/cpu-layers build-hybrid-preview-dxr/Release/rt_render.exe scenes/cornell.rt "{output}" 32 42 6
```

For rt_nri_vk_gbuffer_probe use the same wrapper with the normal scene
and vertex/fragment SPIR-V arguments, then --position-mode ray-plane
--direct-shadow compute.spv "{output}" --no-visibility --indirect-bounces 3
--indirect-samples 8 --mis. Rebuild host and shaders together.

RT_TRANSPORT_AOV selects beauty (default), visible, direct, indirect1 or
indirect2plus per process. The four layers count 0, 1, 2 or >=3 scattering
events, including delta events. A source hit at depth d and a next-event
sample from depth d-1 share a layer. Preserve sampling even on discarded
contributions. This groups all BSDF lobes. Only use standard RGB output,
not wavefront, spectral, Light Mix, probes or adaptive replay. Five launches
including the independent reference trade repeated tracing for no extra GPU
layer buffers. Sum the four linear layers before ACES or denoising. EXR RGB
is the reference, combined is the sum. PNG previews use ACES without OIDN.

Release RTX 4070 Ti, same room as above. Maximum absolute linear error
4.723e-5, RMSE 3.278e-7, 114 pixels differed by one code at most in PNG.
All 18 EXR channels matched the PFM files exactly on readback. On 64x64
cornell.rt without spheres, CPU and DXR (32 spp seed 42 depth 6) and Vulkan
hybrid (settings above) each reconstructed their own reference within
1e-6 absolute. DXR fog.rt 16 spp seed 42 depth 6 also passed. These check
additivity, not cross-backend parity or agreement with Mitsuba.

## Single-pass transport capture

Add --single-pass before the output directory in the commands above.
The wrapper sets RT_TRANSPORT_AOV=all for a single process, collects
beauty.pfm.<layer>.pfm beside beauty.pfm and normalizes the filenames.
The default remains five independent renders. Compare corresponding layers
with python tools/compare_transport_aov.py out/replay out/single.
Use fresh directories. Rebuild shaders and hosts together. Vulkan reuses
the visibility buffer exclusively, requiring --no-visibility and no Light
Mix. Four float4 records per pixel fit the 128 MiB cap at 1920x1080
without SSAA. DXR writes four additional float4 planes (126.56 MiB in
the output plus the corresponding readback allocation). CPU workers
accumulate four Vec sums per pixel and write four full Vec images.

Grey room, Release inline DXR RTX 4070 Ti, 1920x1080, 1024 spp seed 42,
depth 10, --compact-mesh --env-nee --rr-depth 4 --no-stats. One warm
pair on the same build, replay then single. Summed GPU dispatch 33546.09
vs 6809.69 ms (4.93x). Renderer subprocess wall time including startup,
scene setup and PFM writes 40.291 vs 8.349 s (4.83x), excluding Python
preview, comparisons and EXR packaging. First single run 10.848 s wall,
6947.65 ms dispatch. These are five-output timings, not Beauty-only gains.

Beauty matched exactly. Linear combined vs replay RMSE 7.40e-8 and max
7.63e-6. The combined ACES previews differed at 27 pixels by one code
(exposure 1.5). Single vs its own Beauty RMSE 3.32e-7. All 18 float EXR
channels round-tripped. On the small quad scene above all layers compared
to saved replay passed (CPU exact, DXR and Vulkan max below 1e-7).
No CPU or Vulkan room timing, full suite or Mitsuba comparison.

## Primary lobe capture

Use --lobes instead of --single-pass with tools/transport_aov.py. It sets
RT_TRANSPORT_AOV=lobes and writes Beauty plus seven additive RGB layers
in one render. --exr adds a 27-channel file with reference RGB, seven
named layers and combined RGB. Sum the seven layers in linear space.

* diffuse includes base color, local cloth, paint and diffuse leaf transmission.
* specular includes direct GGX highlights on uncoated rough conductors.
* reflection includes indirect GGX reflection, mirrors and glass reflection.
* refraction tracks the transmitted branch of a primary glass hit.
* sss selects nonlocal cloth transport with a displaced shading point.
* coat is the interface contribution from varnish. CPU and DXR carry
  the per-channel interface / total ratio from the first scattering event
  along the path, evaluated separately for each direct light direction.
* visible contains camera-visible environment, unlit surfaces and emitters.

These labels follow the camera event through later bounces. SSS here is
a cloth diffusion approximation, not general volumetric subsurface scattering.
Vulkan preview uses its single GGX response as coat on varnish. Felt now
uses an isotropic tangent-plane Gaussian displacement on 32% of primary
pixels projected onto nearby matching surfaces, with original albedo and
normal. This affects ordinary Vulkan felt renders too. It can bridge narrow
gaps and does not reproduce the CPU/DXR yarn walk. Rebuild SPIR-V and host
together. Vulkan needs room for seven float4 records per pixel in a single
storage buffer and cannot share it with Light Mix or visibility output.

Run the commands above with scenes/transport_lobes.rt, CPU/DXR 128 spp
seed 42 depth 6, Vulkan 3 bounces 8 samples MIS. Run
python tests/transport_lobes.py out/lobe-render out/lobe-dxr out/lobe-vk
to verify nonempty layers, panel positions and closure. Max absolute
reconstruction errors 4.73e-7, 1.21e-6 and 2.38e-7 respectively. Previous
four-depth captures also passed compare_transport_aov.py on all backends.

Grey room Release inline DXR, RTX 4070 Ti, 1920x1080, 1024 spp seed 42
depth 10, compact mesh, environment NEE, RR from 4, no stats. One dispatch
8200 ms. Beauty exactly matched the previous depth capture. Combined vs
Beauty RMSE 3.05e-7, max absolute 4.73e-5. ACES exposure 1.5 differed at
92 pixels by one code. All 27 EXR channels round-tripped. No full-room
CPU/Vulkan timings or Mitsuba comparison.

## Light Mix by primary component

Use tools/transport_aov.py --light-mix (not the renderer's unit-white
--light-mix option). RT_TRANSPORT_AOV=mix captures a source-major matrix
of scene-linear RGB contributions with the authored light colors. Each
source (environment, unlit remainder, light0, light1, ...) has all seven
components from the preceding section. Numbered sources follow emitter
primitive order. Use full-frame surface rendering with uniform emitter
sampling, ordinary inline DXR or Vulkan --no-visibility. Do not combine
with other AOV options. Rebuild the host and shaders together.

The rt-light-lobes-v1 manifest is consumed by tools/light_mix_compose.py.
--config sets global gains. --lobe-config maps component names to independent
Light Mix states or keyframes. Both gains multiply. A light RGB value here
is a multiplier, so a zero channel cannot be restored. Existing v1/v2
unit-white captures retain their original behavior. For example use

```json
{"diffuse":{"light_overrides":{"0":[1.5,0.8,0.4]}},
 "reflection":{"light_intensity_overrides":{"1":0.25}}}
```

Save as edit.json. For the room, add two ceiling panels to a copy of
after.rt, then generate comparisons without retracing.

```
python experiments/aesthetic/grey_light_mix.py --prepare out/grey-weave/living-room
python tools/transport_aov.py --light-mix --exr --exposure 1.5 out/grey-matrix build-hybrid-preview-dxr/Release/rt_dxr.exe out/grey-weave/living-room/mix.rt "{output}" 1024 42 10 --compact-mesh --env-nee --rr-depth 4 --no-stats
python experiments/aesthetic/grey_light_mix.py out/grey-matrix
python tools/light_mix_compose.py out/grey-matrix out/edit.pfm --lobe-config edit.json
```

1920x1080 RTX 4070 Ti Release DXR, one dispatch 15589 ms. The 28 layers
plus Beauty occupy 917.6 MiB of float4 output plus readback. Cost scales
linearly with emitter count. Vulkan requires the entire matrix to fit
one storage buffer. Reconstruction RMSE 4.69e-7, maximum absolute error
4.61e-5. All 90 EXR channels matched their PFMs. Preview ACES exposure 1.5,
no denoising. The evening variant is an artistic grade of the same sky.

Use scenes/transport_light_mix.rt in the preceding small-scene tests
with --light-mix and run tests/light_lobe_mix.py on the three directories.
Changing only the second emitter from (10,10,10) to (2,5,8) and rerendering
vs multiplying its layers by (0.2,0.5,0.8) gave maximum linear differences
4.67e-7 CPU, 1.10e-6 DXR and 2.68e-7 Vulkan. Independent changes to lobes
need not correspond to a physical light. No Mitsuba or full-suite comparison.

## Measured LED strip pilot

experiments/aesthetic/grey_led.py follows [LED experiment 136](https://github.com/lagmajin/led-research/blob/f7e24f3/experiments/led/136-virtual-photometry/note.md).
Use the extracted SIRS ACUVIVID-24CV55-4016 IES and TM-27 SPDX linked
there and the CIE 1931 2 degree 360–830 nm CSV. Inputs are not bundled.

```
python experiments/aesthetic/grey_led.py out/grey-weave/living-room strip.ies strip.spdx CIE_xyz_1931_2deg.csv
```

Render led-white.rt and led-measured.rt with the previous inline DXR
settings (1024 spp, seed 42, depth 10, environment NEE and RR from 4).
Eight uniform one-sided 11.75 by 0.5 inch emitters in two ceiling rows.
Both use 328.635 downward lm per strip integrated on the existing 1 degree
grid. The measured variant applies the normalized profile and SPD color.
The 329.330 lm spectral integral is an independent check, not a multiplier.
One scene unit of Y is assumed to be 100 cd/m². Sky multiplier .035 and
ACES exposure 1.5 are artistic settings. No absolute room calibration.
RTX 4070 Ti 1920x1080 Release single dispatch 14.21 vs 14.83 s. Both
PFMs finite. This changes color and beam together, not an isolated test
of either. No CPU, Vulkan, Mitsuba or full suite verification for this pilot.

## Desk illuminance and interactive dimming

Build rt_lux with the CPU core. For CPU, inline DXR or Vulkan capture the
same scene with tools/transport_aov.py --light-mix as described above.
The meter is a shared CPU calculation. It expects metre geometry, +Y up,
a horizontal sensor in free space and a common cd/m² per linear Y unit
for all numbered quad sources. Do not reuse readings across changes to
geometry, materials, emitter order, profiles or reference intensity.
For a strip, place a quad with a 0.29845 m U edge and 0.0127 m V edge,
cross(U,V) pointing out of the emitting surface. Move or rotate the quad
to reposition the light. The pilot uses eight separate strips.

Example after preparing the measured room (PowerShell 7):

```
$bin = "build-hybrid-preview-dxr/Release"
$scene = "out/grey-weave/living-room/led-measured.rt"
python tools/transport_aov.py --light-mix --exposure 1.5 out/led136/capture "$bin/rt_dxr.exe" $scene "{output}" 1024 42 10 --compact-mesh --env-nee --rr-depth 4 --no-stats
& "$bin/rt_lux.exe" $scene 2.78 .630 -1.604 100 65536 > out/led136/meter.json
python tools/light_mix_dimmer.py out/led136/capture out/led136/meter.json out/led136/dimmer.html
python tools/light_mix_compose.py out/led136/capture out/edited.pfm --meter out/led136/meter.json --config dimmers.json
```

Open the local HTML and save the sliders as dimmers.json. The preview
uses reduced resolution, square-root quantized source images clipped
at 64, and a simple display curve. The saved gains apply to original
linear PFMs. No exposure, display transform or artistic lobe adjustment
changes the physical meter. The meter excludes sky and unlit materials
even though they remain in the image. It does not predict changes in
spectral output with current or temperature.

Direct illuminance uses a 64 by 64 midpoint rule per emitting quad with
visibility, both cosines and inverse squared distance. Indirect uses
cosine-weighted sensor rays with weight pi, rejects primary light hits,
and accumulates numbered emitter paths up to depth ten. RGB is converted
to photopic Y after per-source gains. This is a simulation estimate,
not a calibrated field measurement. No volume or light linking.

The Grey & White Room table point is about 1.5 mm above the surface.
At 65536 samples, full output gave 105.415 lx direct and 8.599 lx
reflected. Half power gave 57.007 lx total and off gave zero. DXR Release
RTX 4070 Ti 1920x1080 1024 spp, one dispatch 15.59 s. Comparison previews
use fixed ACES exposure multiplier 3. Linear reconstruction RMSE 4.04e-8.
A two-strip 96x64 scene exercised actual profile capture and recomposition
on CPU/DXR (256 spp) and Vulkan (16 area samples, three bounces, eight
continuations, MIS). All closed. The same CPU meter gave 62.87 lx.
The Vulkan probe still has scene restrictions including opacity maps.
The full Grey Room was only rendered on DXR. CTest desk_lux checks
the analytic centred square, calibration, blocking and dimming.

## Directional upholstery and varnish under the measured LED rig

Use these directives after defining the fabric and varnish finishes. Omit
them for the baseline. All three paths use include/surface_optics.inc.

    surface-optics SofaBSDF fiber-sheen
    surface-optics FloorBSDF layered-wood
    surface-optics TableWoodBSDF layered-wood

The UV tangent approximates yarn/grain direction, so orient UVs to match
the texture. Crossed slopes and an azimuthal Charlie sheen approximate
fabric. The footprint fade assumes metric UVs. Two anisotropic GGX lobes
model varnish, attenuating the broad lower return on entry and exit.
This ignores internal bending and repeated returns. Parameters are artistic,
not measurements of the room materials. Vulkan retains approximate diffusion.

Run python experiments/aesthetic/grey_optics.py <led-measured.rt> <rt_dxr.exe>
<fresh-output-directory> with the 8-strip ACUVIVID-24CV55-4016 scene above.
The script also creates a sibling scene to preserve relative asset paths.
Windows Release, RTX 4070 Ti, DXR 1920x1080, 1024 spp, seed 42, depth 10,
RR 4, compact mesh, environment NEE, full LED power, sky 0.035, ACES x3,
no denoising. One pair took 15730 / 16916 ms (+7.5%). Floor highlights
changed most, sofa sheen was subtle and isolated bright samples remain.

For the two-light test append surface-optics cloth fiber-sheen and
surface-optics wood layered-wood on separate lines to scenes/transport_light_mix.rt.
At 96x64, tools/transport_aov.py --light-mix and tests/light_lobe_mix.py
passed with maximum absolute linear reconstruction errors 4.74e-7 CPU,
1.41e-6 DXR (128 spp, seed 42, depth 6) and 3.51e-7 Vulkan hybrid
(ray-plane, MIS, 3 bounces, 8 samples). This tests closure, not agreement
with Mitsuba or identical appearance across backends.

### GPU readback and host parallelism

Configure -DRT_TBB_READBACK=ON with TBB_DIR pointing at oneTBB's CMake
package for pixel-parallel DXR accumulation/unpacking and up to four
concurrent Vulkan transport layer writers (all 30 test PFMs identical
to serial output). Default OFF. Vulkan still waits for GPU completion.

On the same two-light fixture resized to 1920x1080 run rt_dxr.exe scene.rt
image.pfm 1 42 5 --no-stats --batch-passes 12 with and without
--async-readback. This requires CPU summation and one pass per submission.
A second float4 buffer costs 31.64 MiB. The previous fenced image can
be summed while the GPU renders the next. Pixel addition order is fixed.
With oneTBB enabled in both cases, two ABBA runs (4 trials each) gave
median batch_tail_ms 82.48 vs 67.16 (-18.6%, excludes first pass).
Whole invocation including startup and output was 764 vs 785 ms, so no
end-to-end speedup was demonstrated. All eight PFMs matched byte for byte.
This does not measure oneTBB in isolation or accelerate the single room shot.

### Resident geometry and pipelined setup

Run python experiments/aesthetic/grey_resident.py dxr build-hybrid-preview-dxr
<edited-scene.rt> <fresh-directory> or substitute vk and build-hybrid-preview-vulkan.
Use the scene generated by grey_optics.py above. Windows Release with oneTBB,
RTX 4070 Ti, 1920x1080, 373645 triangles, 8 measured LED strips.
Wall time includes launch, setup, readback, output and shutdown, excluding
hashing. Four trials per cell in forward/reverse order twice. No warmup.
The first DXR single took 7465 ms. Medians in ms follow.

| Work | DXR | Vulkan |
|---|---:|---:|
| Single | 1426.04 | 2990.24 |
| Single with --pipeline-setup | 1122.51 | 2141.94 |
| Three resident draws | 1460.11 | 3609.33 |
| Three with setup and DXR --async-readback | 1159.44 | 3023.88 |
| Previous row plus --copy-queue | 1178.03 | 3197.19 |

Compare within columns. DXR uses 4 spp, depth 10, RR 4, compact mesh,
seed 42. Existing --batch-passes 3 averages three successive seeds on
the host. Vulkan hybrid direct shadow repeats the same raster and ray
query work with --resident-frames 3 and copies only the last image.
Both retain geometry, acceleration structures and pipelines inside one
process. Neither offers persistence across processes. All corresponding
PFMs matched byte for byte (DXR single and average tested separately).
A separate DXR 1024 spp run with environment NEE and both setup and copy
flags also matched the earlier full quality PFM. No cross-API parity or
Mitsuba comparison was made. Vulkan --allow-ambiguous-edges disables
edge neighbor correction on non-manifold edges in all five cases. These
edges can still show seams. Default strict rejection is unchanged.

Setup overlaps device initialization with parsing (except DXR preview),
and material PFM reads/mips with geometry staging. DXR submits BLAS/TLAS
before joining the material worker. Vulkan direct skips the unused CPU BVH
and joins before RayQueryPass creation. Its scene build still depends on
parsed geometry. Scene load timing alone excludes deferred work.
The copy option records image copies on an independent worker and allocator
or command pool, with a DXR fence or Vulkan semaphore between queues.
Vulkan requires a transfer-only family. DXR replays one list per readback
buffer and disallows GPU sums here. Rendering and copying the same output
remain serialized. Queue overhead did not pay off in these trials.
Keep flags opt-in. Small sample counts, concurrent host load during early
Vulkan trials and first-use shader caches limit timing precision.

### Double-buffered frame transfers

Use --frame-pipeline with --batch-passes N in rt_dxr or with
--resident-frames N --no-visibility in rt_nri_vk_gbuffer_probe (N >= 2).
It enables the copy queue and CPU averaging, and needs the transfer-only
family on Vulkan. The two GPU float4 outputs and two host staging buffers
alternate. Completion of copy n releases GPU image n for draw n+2. CPU
sum n releases host buffer n for copy n+2. One in-order sum worker drains
before output. This permits draw n+1, copy n and CPU work n-1 to overlap,
without a claim of continuous hardware concurrency. DXR still fences each
graphics submission for counters and allocator reuse. Only beauty is pipelined.
Full HD adds 31.64 MiB of GPU payload versus a single target and another
31.64 MiB on the host versus a single staging buffer, before alignment.

Vulkan --average-frames copies and averages every draw serially. Both
averaging modes vary area sampling and path seeds by frame. They keep
the original frame-zero seed. Plain --resident-frames still saves the
last draw only. Thus its previous timings do not compare equal work.

Reproduce with the previous grey_resident.py invocation and the following
extra options. Windows Release, oneTBB, RTX 4070 Ti, same measured LED
room, setup pipelined for all modes. Four wall time samples per mode,
two forward/reverse sweeps, medians in ms including startup and file I/O.
Copy queue uses a single GPU output and also enables DXR CPU async sums.

| Experiment | Serial | Copy queue | Double | CPU async only |
|---|---:|---:|---:|---:|
| DXR --frames 8 --spp 4 | 1503.20 | 1436.82 | 1339.15 | 1333.77 |
| DXR --frames 32 --spp 1 | 1717.52 | 1624.02 | 1560.35 | 1743.61 |
| Vulkan --frames 8 --area-samples 2 | 4611.95 | 4552.86 | 4295.56 | n/a |

DXR 32-pass batch_tail_ms (after first graphics submission through final
sum) was 494.74 / 486.25 / 466.70 / 481.51 respectively. This interval
includes the first transfer in double mode only. At 8 passes async alone
was marginally faster. Launch variability and four trials preclude a
universal speed claim. All PFMs within each row had identical SHA-256.
Also checked varying Vulkan samples on the two-light fixture with MIS,
4 area samples, 2 bounces and 2 paths. The 2, 3 and 5 frame averages
differed from each other but matched serial for each count. No GPU
timeline capture, full suite or reference-renderer comparison.

### In-place GPU means and adaptive stopping

Use --gpu-mean with --batch-passes N on DXR or --resident-frames N
--no-visibility on Vulkan (N >= 2). --adaptive-error 0.08 implies
--gpu-mean. This beauty-only mode is separate from CPU --frame-pipeline
and DXR FP64 --gpu-sum. Only one RGBA32F image is read back. DXR still
reads small counters and timestamps. The fourth channel carries signed
pass count (negative after freezing). Adaptive mode adds a device float4
plane, 31.64 MiB at 1080p. See include/frame_moments.inc.

For equal-sized RGB pass estimates, compute a running FP32 mean and the
per-channel Welford M2. Starting with n=4, compare sum(M2)/(n*(n-1))
with the squared tolerance times max(length(mean),0.02)^2. Two consecutive
passes below threshold stop the pixel. All-black means need n>=8.
This heuristic can miss rare paths and bias the result. The independent
sample assumption is approximate. Rasterization and dispatch continue
even for frozen pixels. Do not interpret 0.08 as a bound on image error.

Reproduce with python experiments/aesthetic/grey_moments.py dxr
build-hybrid-preview-dxr <edited-scene.rt> <fresh-directory> or use vk
and build-hybrid-preview-vulkan. Same 8 LED scene and hardware as above,
Windows Release, oneTBB, pipeline setup, 1920x1080, ACES x3, no denoising.
Median wall ms of three cyclic trials including launch and output.
Host is the previous three-stage pipeline. DXR uses 32 passes of 4 spp,
seed 42, depth 10, RR 4, compact mesh and four-pass GPU submission groups.
DXR reference is 256 x 4 spp starting at seed 1079. Vulkan hybrid uses
16 frames at 2 area samples per light. Its reference uses 64 frames
at 16 area samples, with overlapping random keys. References are noisy.

| API | Host ms | GPU fixed ms | GPU adaptive ms | Mean passes | Beauty transfer MiB |
|---|---:|---:|---:|---:|---:|
| DXR | 2525.15 | 2356.61 | 2176.56 | 21.813 / 32 | 1012.5 to 31.64 |
| Vulkan | 7362.13 | 8369.91 | 6630.03 | 9.957 / 16 | 506.25 to 31.64 |

Maximum linear absolute difference of fixed vs host was 1.91e-6 on both.
Against each API's own reference, fixed to adaptive display RGB RMSE
(8-bit) rose 8.28 to 9.14 on DXR and 7.93 to 9.03 on Vulkan. Grain is
more apparent near table legs. Linear HDR RMSE went 0.03188 to 0.03028
and 0.03024 to 0.02911 respectively. Bright outliers and clipping can
change the ranking. Vulkan fixed was slower despite much lower transfer.
Timing combines scheduling, memory and shading changes. Three trials
cannot isolate their individual costs. No full suite or Mitsuba run.

### Variance guard and active pixel dispatch

For GPU means with --adaptive-error, --variance-guard runs a selection
pass then masks a dense trace. --compact-active applies the same guard
and builds a GPU work list instead. Both are optional. Five initial
passes run dense. Each later pass reads the previous mean and Welford
M2 before any new samples are written. A local candidate stays active
if one of its four axial neighbors exceeds 1.5 times the base relative
standard error target (using that neighbor's mean). This can cross
material edges and is a heuristic, not a bound on bias.

For dim pixels (previous RGB length below 0.035), glossy primary hits
and substantial indirect return, multiply the local tolerance by the
smallest applicable factor of 0.70, 0.65 and 0.80 and require at least
eight passes. The indirect proxy compares the RGB norm of the residual
after direct lighting to 35% of the pass norm. DXR includes early returns
before the first lighting checkpoint in this proxy. Bright emitters can
therefore receive extra samples. Material and indirect flags persist.

Each 8x8 group reserves space once for its active lanes. Dispatch width
is 128 groups, height is ceil(active/8192), including zero. Padding
lanes exit before tracing. Pixel IDs restore camera coordinates and RNG.
DXR copies 12 argument bytes on-device before ExecuteIndirect. Vulkan
uses vkCmdDispatchIndirect on the storage buffer header. The selector
still visits every pixel. The list or mask uses 4 bytes per pixel on DXR
and one 16-byte storage record per pixel on Vulkan. No CPU queue readback.

Use the previous grey_moments.py invocation with --queue, optionally
--reference <matching-reference.pfm> and --guard-error <value>.
Three cyclic trials per configuration on the same 1920x1080 room,
RTX 4070 Ti, Windows Release with oneTBB. The original adaptive mode
always uses 0.08. Caps and references match the GPU means section.
All three modes use the same build within each API. The baseline
PFMs matched the previous revision. Guarded and compact PFMs matched
exactly in all runs. Timings include setup and output. GPU timestamps
cover dispatches on DXR and the hybrid workload on Vulkan.

| API / guard error | Previous / dense / compact wall ms | Same GPU ms | Previous / new mean passes | Display RMSE |
|---|---|---|---|---|
| DXR 0.08 | 2267 / 2395 / 2348 | 1208 / 1388 / 1342 | 21.81 / 28.63 | 9.14 / 8.29 |
| DXR 0.18 | 2137 / 2083 / 1871 | 1198 / 1081 / 897 | 21.81 / 18.33 | 9.14 / 8.94 |
| Vulkan 0.08 | 6014 / 7112 / 7176 | 4135 / 5175 / 5240 | 9.96 / 12.97 | 9.03 / 8.00 |
| Vulkan 0.18 | 6248 / 6234 / 6305 | 4454 / 4419 / 4471 | 9.96 / 10.35 | 9.03 / 8.34 |
| Vulkan 0.26 | 6392 / 5964 / 5709 | 4561 / 4088 / 3851 | 9.96 / 9.13 | 9.03 / 8.70 |

The faster settings were explored on this room, not chosen on held-out
data. Display MAE went from 5.32 to 5.46 (DXR 0.18) and 4.50 to 4.55
(Vulkan 0.26). Linear RMSE went from 0.03028 to 0.02936 and 0.02911 to
0.02879 respectively. At equal 0.08, more work reduced display error
but raised linear RMSE to 0.03173 and 0.02984. Isolated LED outliers
remain. The queue alone is not consistently profitable. Neither setting
is enabled by default. Small trial counts, startup variation (including
a 6.28 s first DXR baseline), single seeds and noisy references limit
precision. No full suite or Mitsuba comparison.

Run python tests/active_queue.py <rt_dxr.exe> or pass the Vulkan
probe with --shaders <nri-shaders>. On a 107x83 mixed-material fixture
the mask and queue agreed on 97303 pixel passes (DXR) and 87669 (VK).
Turning the camera away produced 71048 on both, exactly eight per
pixel with four subsequent empty indirect dispatches.

## Adaptive firefly resolve

Use --gpu-mean --adaptive-error T with --firefly-resample or
--adaptive-denoise on the DXR batch or Vulkan hybrid resident path.
Both imply the neighborhood guard. Add --compact-active for the queue.
Keep these off for raw Monte Carlo means. The latter filter includes
the former. Neither feeds filtered samples into future statistics.

Each pass updates two scalar Welford pairs for luminance on paths
with a glossy primary and for indirect lighting. These overlap and
are proxies, not disjoint BSDF components. Each can veto convergence
at 0.72 and 0.82 times the relative budget respectively. From pass
four, a rise over 4 times the previous mean, 0.02 and 3 estimated
noise scales (sum of RGB sample variances) holds the pixel active
for up to four more passes within the cap. A rare event first sampled
after stopping cannot be detected.

A separate GPU resolve reads a frozen 5x5 neighborhood gated by
first-frame normals and distances. Only unstable high outliers with
local support get a luminance limit. Optional smoothing weights by
estimated noise and color distance. Without a relative luminance
gate, a very noisy neighbor could pass that distance test by inflating
its own denominator. In the first Vulkan trial, bright residuals rose
from 3 after suppression to 123 with smoothing. Rejecting neighbors
above 2.5 times center luminance plus 0.0005 for smoothing and
limiting the post-filter rise reduces leakage. This biased estimator
can attenuate true highlights, texture and caustics. Guide mismatch
is possible at silhouettes. Compared with compact dispatch, extra
float4 planes cost 94.92 MiB DXR and 63.28 MiB Vulkan at 1080p
(Vulkan reuses the queue for scratch). One 31.64 MiB readback.

Run experiments/aesthetic/grey_moments.py with the same LED scene,
--fireflies and --guard-error 0.18 (dxr) or 0.26 (vk). Windows
Release, RTX 4070 Ti, 1920x1080. Four cyclic trials per mode, median
process times include startup. GPU timings use the backend dispatch
or workload timer. Reference PFMs use DXR 256 x 4 spp or Vulkan
64 frames with 16 area samples. Single scene, finite references,
possible sample correlation and startup variation limit conclusions.
Display RMSE uses 8-bit ACES at 3x exposure. Bright counts use mean
display RGB above reference by more than 64, including edge errors.

| API | mode | cap | mean passes | process ms | GPU ms | linear RMSE | display RMSE | bright |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| dxr | compact | 32 | 18.325 | 3038.6 | 1909.2 | 0.02936 | 8.944 | 872 |
| dxr | resample | 32 | 18.360 | 2996.7 | 1941.1 | 0.01710 | 8.658 | 169 |
| dxr | denoise | 32 | 18.360 | 3026.1 | 1974.6 | 0.01341 | 5.901 | 33 |
| dxr | fast | 20 | 14.279 | 2520.6 | 1463.8 | 0.01377 | 6.210 | 38 |
| vk | compact | 16 | 9.129 | 6481.2 | 4748.3 | 0.02879 | 8.705 | 127 |
| vk | resample | 16 | 9.149 | 6625.2 | 4858.9 | 0.02161 | 8.549 | 3 |
| vk | denoise | 16 | 9.149 | 6542.8 | 4762.9 | 0.02059 | 6.760 | 2 |
| vk | fast | 11 | 8.404 | 6044.5 | 4303.6 | 0.02075 | 7.226 | 4 |

Compact is the previous queue. Resample adds both signal tests,
spike holds and suppression. Denoise adds smoothing. Fast uses the
same denoiser with a smaller cap. At equal cap GPU costs rose by
3.4% DXR and 0.3% Vulkan. Reducing the cap saved 23.3% and 9.4%
of GPU time versus compact, with smoother fabric and softer floor
reflections. The final timing series ran after compilation. All eight
PFMs matched the preceding run byte for byte. Compact also matched
the previous implementation's stored room results.

tests/active_queue.py with each --filter on both APIs matched mask
vs queue exactly (mixed 97303 DXR and 87718 VK, empty 71048 each).
No full suite, CPU or Mitsuba rerun for these GPU-only modes.

## Split denoising and highlight support

Use --split-denoise in place of --adaptive-denoise. Both require
--adaptive-error. The new mode keeps the same sampling decisions
and adds two float4 planes (63.28 MiB extra at 1080p) for albedo
and roughness, reflected radiance and maximum observed pass luminance.
Normals and hit distances reuse the existing guide. Only the resolved
beauty crosses to the host. Existing filters remain selectable.

The primary response partitions contributions before filtering.
For wood and cloth, use the direction-dependent coat or sheen share.
Single-lobe glossy and delta materials go to the view-dependent side
(including glass transmission). The remainder is the diffuse estimate.
This is a denoising approximation, not a full decomposition of all AOVs.
DXR averages jittered albedo from sample zero of each pass.
Vulkan records the initial raster/ray-plane guide. Geometry guides
remain first-frame estimates and may disagree near silhouettes.

A 5x5 gather remodulates diffuse neighbors by the center-to-neighbor
albedo ratio with a 0.055 floor. Reflection stays in RGB. Both weights
use normal, depth, roughness and albedo edges. An initially narrow
specular filter left speckles on the floor. Letting high uncertainty
broaden that filter reduced the Vulkan short-run floor detail RMSE
from 9.56 to 7.45. A bright unstable pixel must also have a dominant
pass (>31% of accumulated luminance) and little stable nearby support
before clipping. This heuristic cannot prove the origin of a highlight.
Rare caustics can still be lost and repeated spikes can survive.

Use the LED room and --guard-error settings above with --split
instead of --fireflies. Windows Release, RTX 4070 Ti, 1920x1080,
three cyclic trials per mode, medians. Fast is the preceding combined
filter, split has the same cap, short lowers the cap. Same references
and exposure as above. Single seed, possible Vulkan sample correlation,
startup and clock variation limit timing and error comparisons.

| API | mode | cap | passes | process ms | GPU ms | linear RMSE | display RMSE | bright |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| DXR | fast | 20 | 14.279 | 2595 | 1528 | .01377 | 6.210 | 38 |
| DXR | split | 20 | 14.279 | 2604 | 1537 | .01372 | 6.108 | 32 |
| DXR | short | 16 | 12.546 | 2390 | 1324 | .01403 | 6.350 | 42 |
| VK | fast | 11 | 8.404 | 6611 | 4239 | .02075 | 7.225 | 4 |
| VK | split | 11 | 8.404 | 6109 | 4018 | .02077 | 7.337 | 2 |
| VK | short | 9 | 7.984 | 5893 | 3796 | .02084 | 7.617 | 4 |

Detail is display gray minus the four-neighbor mean after clipping
each patch to its 99th percentile. Projection onto the reference
detail divided by its squared norm measures aligned contrast (1 for
reference). It can include shared noise. Report contrast / detail RMSE
for the sofa (1510,746,240,52) and floor (700,950,210,100).

| API | patch | fast | split | short |
|---|---|---|---|---|
| DXR | sofa | .309 / 4.60 | .344 / 4.46 | .342 / 4.47 |
| DXR | floor | .110 / 4.11 | .213 / 3.70 | .214 / 3.64 |
| VK | sofa | .604 / 3.39 | .718 / 2.77 | .718 / 2.77 |
| VK | floor | .169 / 7.52 | .207 / 7.38 | .215 / 7.45 |

DXR short initially lost weave contrast (.258). Retaining the first
roughness and weakening smoothing on jittered woven surfaces restored
it. Short reduced GPU time by 13.4% DXR and 10.5% VK relative to fast
but increased global display RMSE. No general equal-budget speedup
is claimed. On bright edges (reference gray >190, horizontal neighbors
both >165, at least one side at distance three <145), losses over
40 levels stayed at 6/5624 DXR and 11/6230 VK in all modes. This
includes windows and is not ground truth for specular highlights.

Both backends passed tests/active_queue.py --filter split-denoise
on mixed and empty fixtures. VK timed before the DXR-only signed
roughness adjustment reproduced both split PFMs exactly after rebuild.
Verified affected Release variants on hardware, no CPU, Mitsuba or
full regression sweep. Baseline measured in the same build, not
bit-identical to the previous binary.

## Split residual feedback

--feedback-denoise implies --split-denoise and requires adaptive error.
The selection dispatch computes a pilot 5x5 lobe-separated resolve
after six passes, before tracing pass seven. Estimate risk as
(0.18 * squared RGB correction + 0.35 * estimated mean variance)
divided by (tolerance * max(filtered luminance, 0.002)) squared.
This is a dimensionless heuristic. It is not an unbiased estimate
of the error to a reference. No reference enters the render.

Low and intermediate risk can cap work at 6, 8 or 11 passes.
The high band requests 14 passes even if the old guard would stop,
bounded by the global cap. Extreme risk, missing guides, insufficient
history, bright regions, low roughness, jittered fabric and strong reflections keep
the original guarded schedule. A pending spike hold overrides early
stopping. The target is computed once, then reused in the final
output scratch plane on DXR or the unused y word of each queue slot
on Vulkan. Queue writes touch only x. No additional allocation or
readback. No filtered radiance enters the accumulated estimates.
The final filter expands to 7x7 away from sharp reflections and
adjusts albedo modulation and neighbor rejection. Vulkan keeps
stricter acceptance for low roughness under the static guide.

The first aggressive cutoff reduced DXR mean passes from 12.55 to
10.21 but raised display RMSE from 6.35 to 6.76 (VK 7.62 to 8.08).
A wider kernel on glossy surfaces also lost floor contrast. These
trials informed tuning on this very scene. Results below compare
the entire mode including the final filter, not scheduling alone.

Run grey_moments.py --feedback on the LED room with --guard-error
0.18 (DXR, 16 passes x 4 spp) or 0.26 (VK, 9 frames, area 2).
Both use --compact-active. Windows Release, RTX 4070 Ti, 1920x1080.
Same binary, previous short mode vs feedback, ABBA twice. GPU and
process medians of four, same references and metrics as above.
The first DXR baseline process took 6752 ms. GPU clocks and cache
state vary, so timing differences are less reliable than work counts.

| API | mode | passes | process ms | GPU ms | linear RMSE | display RMSE | display MAE | bright |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| DXR | short | 12.546 | 2344 | 1313 | .014027 | 6.350 | 3.109 | 42 |
| DXR | feedback | 11.901 | 2212 | 1178 | .013662 | 6.116 | 2.906 | 33 |
| VK | short | 7.984 | 5879 | 4002 | .020841 | 7.617 | 3.121 | 4 |
| VK | feedback | 7.721 | 5720 | 3825 | .020832 | 7.559 | 3.080 | 4 |

Detail measurements in the same patches (aligned contrast / RMSE).

| API | patch | short | feedback |
|---|---|---|---|
| DXR | sofa | .342 / 4.470 | .374 / 4.474 |
| DXR | floor | .214 / 3.645 | .237 / 3.525 |
| VK | sofa | .718 / 2.769 | .739 / 2.827 |
| VK | floor | .215 / 7.450 | .218 / 7.455 |

Mean work fell by 5.1% DXR and 3.3% VK. GPU times fell by 10.2% and
4.4% respectively. Global errors improved, with a small rise in local
high-frequency error on fabric and the Vulkan floor. More contrast
can also amplify noise. One room, seed and finite references cannot
guarantee quality elsewhere. The new mode remains optional. In
tests/active_queue.py --filter feedback-denoise the odd-size mask
and compact results agreed byte for byte at 97295 mixed pixel passes
DXR, 87686 VK and 71048 empty each. Tested the relevant DXR compute
variants and VK hybrid probe, no full suite, CPU or Mitsuba rerun.

## Repeated split residual feedback

--iterative-denoise uses the same GPU mean and adaptive error setup as
--feedback-denoise. Checkpoints follow passes 5, 7, 10 and 13 when a
further pass exists. Each uses a 3x3 split estimate from the immutable
snapshot. Compare the correction to the raw mean and the change in
filtered luminance since the last usable checkpoint. Combine both
squared differences with the estimated variance. A negative decision
pauses the pixel until the next checkpoint. Zero delegates to the
ordinary guard. Positive decisions explicitly resume previously
paused pixels with large changes. Spike holds take priority.
Very noisy active pixels skip the pilot when the variance term alone
is large relative to raw brightness. Paused pixels remain eligible
for reevaluation. No filtered value enters the raw running statistics.

The scratch output on DXR holds the decision and last pilot luminance.
Vulkan uses the y and z words of queue slots, independent of compact
IDs in x. Extra image readbacks and full-resolution allocations are
both zero. The price is more neighborhood reads and computation in
the selection pass. Final filter weights and support were tuned too.
Performance and quality numbers measure the combination.

Use experiments/aesthetic/grey_moments.py with --iterative, --guard-error
0.18 (DXR) or 0.26 (VK), adding --bedroom for Bedroom patch coordinates.
The Grey & White Room uses the previous LED setup. Bedroom is SlykDrako's
[CC0 scene](http://www.blendswap.com/blends/view/17385) from
[Bitterli's archive](https://benedikt-bitterli.me/resources/), converted
at 1920x1080 with its original diffuse sheet and wood maps and window
emitters. Sheet detail measures printed texture, not a fiber BSDF.
Reference per backend and scene as above (DXR 1024 spp, VK 64 frames
and 16 area samples). Display is ACES at 3x. Compare the same Release
binary and frame caps (DXR 16 x 4, VK 9 with area 2). Windows, RTX
4070 Ti, ABBA twice, four-trial medians. Single seed and tuning on both
scenes limit generalization. References retain noise and some VK
samples can be correlated.

| scene | API | mode | passes | process ms | GPU ms | linear RMSE | display RMSE | bright |
|---|---|---|---:|---:|---:|---:|---:|---:|
| room | dxr | feedback | 11.901 | 2391.3 | 1357.5 | 0.013662 | 6.116 | 33 |
| room | dxr | iterative | 11.375 | 2295.3 | 1266.9 | 0.013813 | 6.092 | 33 |
| room | vk | feedback | 7.721 | 5709.7 | 3792.1 | 0.020832 | 7.559 | 4 |
| room | vk | iterative | 7.418 | 5559.3 | 3641.6 | 0.020854 | 7.523 | 4 |
| bed | dxr | feedback | 13.585 | 3016.2 | 1385.9 | 0.114596 | 5.835 | 260 |
| bed | dxr | iterative | 12.350 | 2742.9 | 1239.7 | 0.113214 | 5.736 | 215 |
| bed | vk | feedback | 7.763 | 8649.3 | 4672.7 | 0.375956 | 4.906 | 15 |
| bed | vk | iterative | 7.094 | 8131.2 | 4311.8 | 0.375860 | 4.885 | 19 |

| scene | API | patch | single contrast | single error | repeated contrast | repeated error |
|---|---|---|---:|---:|---:|---:|
| room | dxr | sofa | 0.3736 | 4.4739 | 0.3620 | 4.4630 |
| room | dxr | floor | 0.2369 | 3.5254 | 0.2341 | 3.4561 |
| room | vk | sofa | 0.7392 | 2.8271 | 0.7389 | 2.7728 |
| room | vk | floor | 0.2177 | 7.4555 | 0.2075 | 7.4478 |
| bed | dxr | sheet | 0.2182 | 1.5598 | 0.2130 | 1.3896 |
| bed | dxr | floor | 0.4533 | 2.8856 | 0.4562 | 2.5609 |
| bed | dxr | wardrobe | 0.0859 | 2.7938 | 0.0883 | 2.3525 |
| bed | vk | sheet | 0.6300 | 1.5827 | 0.5980 | 1.5059 |
| bed | vk | floor | 0.6171 | 2.9741 | 0.5955 | 2.8602 |
| bed | vk | wardrobe | 0.5076 | 2.9777 | 0.4826 | 2.9102 |

Detail metrics follow the preceding section. Bedroom patches (x,y,w,h)
are sheet (1040,817,174,78), floor (1400,1010,280,60), wardrobe
(512,400,100,205). Error fell on all ten patches but aligned contrast
also fell on eight. This can mean softer details. Display RMSE fell
in each case. Grey-room linear error increased slightly and Bedroom
VK had four more bright residual pixels. These checks do not imply
that every region or every scene benefits.

The first drift-based schedule increased Bedroom DXR work from
28,169,997 to 28,439,980 pixel passes. Restricting forced resumption
to lagging pixels, tightening detail thresholds and skipping redundant
guard checks brought it down to 25,608,369. Median GPU time dropped
6.7% DXR and 4.0% VK in the grey room, 10.5% DXR and 7.7% VK in
Bedroom. Timing variation can be comparable to small differences.
tests/active_queue.py --filter iterative-denoise matched masked and
compact outputs exactly on the odd-size fixture (96805 DXR, 86338 VK,
71048 empty on both). Relevant Release variants ran on hardware.
No full suite, CPU or Mitsuba rerun.

## Detail preserving HDR resolve

Use --detail-denoise in place of --iterative-denoise. Both still need
--gpu-mean --adaptive-error T, with --compact-active optional. The
same include implements both backends. No extra dispatch or history
plane. The new mode is experimental. Reproduce the above experiment
with grey_moments.py --detail instead of --iterative, keeping --bedroom
for Bedroom, --guard-error .18 for DXR and .26 for VK.

Research transfer (revisions in docs/sources.json):

* GraphicsLab shaders/lib/indirect_budget.hlsli inspired the 3x3
  pilot variance estimate. Blend 8% of the eight neighbors' capped
  contributions into the decision, counting rejected taps as zero.
  No reprojection or fixed-sum budget transfer.
* wavelet-render-research experiments/expD_shrinkage.mjs motivated
  soft thresholding on normalized pairs of albedos. Use surviving
  detail to modulate diffuse remapping, attenuating the gain on large
  discontinuities. This is neither a complete DWT nor a SURE fit.
* provable-skips experiments/montecarlo/393-jackknife-mean-skip-bootstrap
  motivated computing the mean without the peak pass as
  max(0,(n Y - peak)/(n-1)). Only use it in the final filter for
  isolated, unstable pixels. No replay, no change to raw moments.
  A rare true reflection can still be attenuated. This is a biased
  heuristic, with cancellation possible in float, no proof of safe skips.
* led-research renderer/office_mixed_denoise.py inspired measuring
  scene-linear mean Y drift and positive residual RMS in addition
  to display outliers. No independent half-frame reconstruction.
* computational-finance-cg weight_clipping_bias_variance.jl and
  rr_efficiency_multiseed.jl inform the checks for bias and the limit
  of same-seed timings. Deferred rendering-research-sub1 gradient
  clipping (no mixture optimization here), camera-research PSF and
  LightRaysLensFlareSim ghosts (optical changes confound the comparison),
  OzakiFluids panel caching, nuclear-transport-research absorption
  thresholds and provable-skips bucket calibration (different workloads).

These are combined adaptations, not benchmarks of donor implementations.
Same scenes, reference images, hardware, caps and ABBA protocol as
above. Bright counts use mean RGB display residual above +64; the
linear metric uses all RGB components before display conversion.

| scene | API | mode | passes | process ms | GPU ms | linear RMSE | display RMSE | bright |
|---|---|---|---:|---:|---:|---:|---:|---:|
| room | dxr | iterative | 11.375 | 2183.1 | 1176.4 | 0.013813 | 6.092 | 33 |
| room | dxr | detail | 10.968 | 2138.1 | 1142.2 | 0.013861 | 6.130 | 27 |
| room | vk | iterative | 7.418 | 5281.2 | 3421.8 | 0.020854 | 7.523 | 4 |
| room | vk | detail | 7.139 | 5074.1 | 3239.9 | 0.020854 | 7.506 | 3 |
| bed | dxr | iterative | 12.350 | 2601.6 | 1183.4 | 0.113214 | 5.736 | 215 |
| bed | dxr | detail | 11.750 | 2557.0 | 1107.9 | 0.112618 | 5.799 | 165 |
| bed | vk | iterative | 7.094 | 7743.1 | 3930.6 | 0.375860 | 4.885 | 19 |
| bed | vk | detail | 6.876 | 7678.0 | 3896.5 | 0.367889 | 4.922 | 25 |

| scene | API | patch | prior contrast | prior error | new contrast | new error |
|---|---|---|---:|---:|---:|---:|
| room | dxr | sofa | 0.3620 | 4.4630 | 0.3820 | 4.4709 |
| room | dxr | floor | 0.2341 | 3.4561 | 0.2592 | 3.4769 |
| room | vk | sofa | 0.7389 | 2.7728 | 0.7490 | 2.7874 |
| room | vk | floor | 0.2075 | 7.4478 | 0.2137 | 7.4526 |
| bed | dxr | sheet | 0.2130 | 1.3896 | 0.2194 | 1.4047 |
| bed | dxr | floor | 0.4562 | 2.5609 | 0.4663 | 2.5698 |
| bed | dxr | wardrobe | 0.0883 | 2.3525 | 0.0897 | 2.3522 |
| bed | vk | sheet | 0.5980 | 1.5059 | 0.6100 | 1.5282 |
| bed | vk | floor | 0.5955 | 2.8602 | 0.6097 | 2.8640 |
| bed | vk | wardrobe | 0.4826 | 2.9102 | 0.4953 | 2.9033 |

| scene | API | mean Y drift prior / new | positive Y RMS prior / new | median GPU time saved |
|---|---|---|---|---:|
| room | DXR | -0.001482 / -0.001519 | 0.005019 / 0.004992 | 2.91% |
| room | VK | -0.002033 / -0.002013 | 0.002409 / 0.002428 | 5.32% |
| bed | DXR | -0.006658 / -0.007050 | 0.063678 / 0.063092 | 6.38% |
| bed | VK | -0.013253 / -0.013092 | 0.095835 / 0.055126 | 0.87% |

Aligned contrast rose on all ten patches, though eight detail RMSEs
rose too. Notice that positive Y RMS (over all pixels with negative
residuals zeroed) fell 42% on Bedroom VK even as the display count
increased. Grey DXR linear error rose 0.35%. Keep opt-in. Bedroom VK
saved 3.06% pixel passes but timing variation exceeds the median
speed gain. Fixed seed, tuning on both scenes, no general speed claim.
Release tests/active_queue.py --filter detail-denoise matched packed
and masked paths exactly (96375 DXR, 85560 VK and 71048 empty on
both). No full suite, CPU or Mitsuba rerun.

## Paired path roulette

Both GPU programs accept --paired-rr independently of filtering. This is
opt-in, and targets the DXR inline surface tracer and Vulkan hybrid
indirect walk. Use at least two paths per pixel per pass for pairing.
Single/odd leftovers use a valid marginal draw. No queue buffers added.

* provable-skips experiments/rendering/03-zero-terms/note.md motivates
  eliminating terms outside their support. Keep the hemisphere checks.
  DXR can also omit a finite shadow query when every RGB channel has
  either zero throughput or zero material response, even if neither
  vector is black. Vulkan stops after a zero response before the next
  query and after a zero tint before lighting. No epsilon test. These
  are zeros of the represented factors under finite arithmetic, not
  proof that the exact real-valued transport is zero. Do not use path
  termination for measuring full glass event counts.
* computational-finance-cg experiments/rr_antithetic_pair_bridge.jl
  motivates complementing the 23-bit ticket within each path pair.
  Hash the pixel/pass key with the pair index and bounce separately
  from direction sampling. For probability q, use ceil(q 2^23)
  winning tickets and divide survivors by this actual grid probability.
  With a uniform ticket, two probabilities p and q give joint survival
  max(0,p+q-1) instead of pq. This reduces the lottery covariance for
  fixed nonnegative tails. It does not establish lower image variance
  against tracing both paths. Real tails, dimension correlations,
  adaptive stopping and filtering matter.
* DXR starts at bounce 2 with floor .75, then .5 until --rr-depth
  (4 here), then the existing eta-corrected policy capped at .95.
  An earlier explicit depth of 1 retains the original first draw.
  Vulkan uses path-count-normalized throughput after the second
  scattering with floor .8125 then .625, bypassing delta events.
  Specifying no indirect walk cannot benefit from Vulkan roulette.
  A fixed .625 floor even on deep DXR paths raised Grey GPU time
  from about 1157 to 1334 ms. Restoring deep termination was important.

Run experiments/aesthetic/grey_moments.py with --paired-rr instead
of --detail (same scene paths, tolerances and --bedroom switch).
Each pair uses --detail-denoise and identical caps. DXR 16 x 4,
depth 10, seed 42 against 256 x 4 seed 1079. VK explicitly traces
3 indirect bounces, 2 paths and 2 area samples per frame for 9 frames.
Use fresh matching VK references (24 frames, 8 paths, 16 area samples).
Never reuse the earlier implicit-depth VK references. Each backend
is compared to its own reference. Windows Release, RTX 4070 Ti,
1920x1080, ABBA twice, four-run medians including first launch.
The denoiser and ACES display are unchanged. Evaluated pixel passes
are not ray counts. No attribution of timing to one optimization.

| scene | API | mode | passes | process ms | GPU ms | linear RMSE | display RMSE | bright |
|---|---|---|---:|---:|---:|---:|---:|---:|
| room | dxr | detail | 10.968 | 2202.3 | 1158.3 | 0.013861 | 6.130 | 27 |
| room | dxr | paired | 11.229 | 2077.3 | 1055.5 | 0.013721 | 6.221 | 22 |
| room | vk | detail | 7.646 | 3046.9 | 881.6 | 0.024038 | 11.021 | 13 |
| room | vk | paired | 7.675 | 2832.8 | 771.3 | 0.024118 | 11.163 | 22 |
| bed | dxr | detail | 11.750 | 2567.0 | 1114.4 | 0.112618 | 5.799 | 165 |
| bed | dxr | paired | 12.052 | 2361.0 | 955.1 | 0.114488 | 5.966 | 189 |
| bed | vk | detail | 7.652 | 5437.5 | 1683.9 | 0.475711 | 6.892 | 166 |
| bed | vk | paired | 7.750 | 5226.6 | 1550.7 | 0.475801 | 7.158 | 201 |

| scene | API | patch | prior contrast | prior error | new contrast | new error |
|---|---|---|---:|---:|---:|---:|
| room | dxr | sofa | 0.3820 | 4.4709 | 0.3934 | 4.4509 |
| room | dxr | floor | 0.2592 | 3.4769 | 0.2481 | 3.4846 |
| room | vk | sofa | 0.6420 | 3.8123 | 0.6413 | 3.8199 |
| room | vk | floor | 0.0833 | 12.0008 | 0.0833 | 11.9994 |
| bed | dxr | sheet | 0.2194 | 1.4047 | 0.2144 | 1.4018 |
| bed | dxr | floor | 0.4663 | 2.5698 | 0.4668 | 2.5849 |
| bed | dxr | wardrobe | 0.0897 | 2.3522 | 0.0967 | 2.3494 |
| bed | vk | sheet | 0.4655 | 1.9686 | 0.4654 | 1.9736 |
| bed | vk | floor | 0.5024 | 3.5057 | 0.5019 | 3.5097 |
| bed | vk | wardrobe | 0.4093 | 3.5625 | 0.4095 | 3.5759 |

GPU time fell 8.87%, 12.52%, 14.30%, 7.91% respectively.
Process time fell 5.67%, 7.03%, 8.02%, 3.88%. VK timings varied
across sessions, so compare only interleaved trials. No claim of
equal quality: all four display RMSEs increased, up to 3.9%, and
only Grey DXR improved linear RMSE. Its sofa contrast increased but
floor contrast fell 4.3%. The bright count increased in three cases.
Single seed and noisy references preclude an image variance claim.
Keep the existing default until multi-seed equal-time comparisons.

tests/paired_rr.cpp (clang++ -std=c++17 -O2) passed seven exhaustive
23-bit grid checks, including q=0, 1/2 and 1. This checks the lottery
with an identity hash. tests/active_queue.py --paired-rr --filter
detail-denoise matched compact and masked PFM bytes and counts
(96441 DXR, 85841 VK, 71048 empty each). No full suite, CPU renderer,
Mitsuba or other GPU rerun.

## Shadow witness and roulette control

--shadow-cv implies --paired-rr. Experimental beauty mode. Run
grey_moments.py --shadow-cv in place of --paired-rr with the same
scenes, --guard-error .18 DXR / .26 Vulkan and --bedroom on Bedroom.
Same full-HD inputs, GPU, frame caps, references and ABBA protocol
as the preceding section. Compare paired and controlled within this
run. Do not compare absolute times from different GPU sessions.

The cache adapts the invalidation idea in provable-skips rendering
274-shadow-exactness-recheck. Unlike its voxel DDA, this stores a
single blocker index per invocation. Never copy a Boolean visibility
to a new segment. Retest the opaque triangle against the new finite
segment. For DXR quads test only the first triangle, a subset even
when the second triangle was the blocker. Reject grazing or edge
hits and the segment ends. This is an FP32 heuristic for ordinary
scene scales, not a proof of agreement with hardware for arbitrary
coordinates. Fall back on uncertainty. No cross-frame invalidation
needed. DXR skips this shortcut on linked, alpha, OMM and clustered
variants. Vulkan excludes receiver and emitter IDs and visibility
output. Single primary samples have little opportunity to reuse.

computational-finance-cg rr_control_variate_bridge.jl uses the known
mean of the roulette indicator Z. At the second scattering add
B (1 - Z/q) before termination, with actual quantized probability q.
The proxy B is the componentwise minimum of a quarter of observed
lighting and 0.04 times path throughput, estimated before this draw.
DXR uses first lighting, Vulkan uses the walk's accumulated radiance.
This proxy depends on radiance units and can be poor in high contrast.
It has zero expected correction under a conditionally uniform draw,
not a guarantee of lower variance. It can produce signed residuals.
Do not infer unbiased images after adaptive stopping and filtering.

Other simultaneous changes: stratify the first DXR BSDF draw for
four paths, tighten the third DXR survival budget, use .75/.5 survival
floors for later Vulkan non-delta continuations, relax the pilot
threshold 25% and increase neighborhood weights in detail resolve.
The last two changes only apply with detail filtering. Aggressively
thinning both early bounces raised display RMSE in all four trials.
A temporally rotated Vulkan proposal was also discarded after Grey
display RMSE rose from 11.16 to 11.73. Numbers below are for the
combined mode and cannot isolate a control variate speedup.

| scene | API | mode | passes | process ms | GPU ms | linear RMSE | display RMSE | bright |
|---|---|---|---:|---:|---:|---:|---:|---:|
| room | dxr | paired | 11.229 | 1889.0 | 1010.5 | 0.013721 | 6.221 | 22 |
| room | dxr | controlled | 11.059 | 1839.5 | 955.7 | 0.013775 | 6.175 | 21 |
| room | vk | paired | 7.675 | 3322.2 | 1327.8 | 0.024118 | 11.163 | 22 |
| room | vk | controlled | 7.593 | 3235.5 | 1262.2 | 0.024017 | 10.772 | 45 |
| bed | dxr | paired | 12.052 | 2243.7 | 947.9 | 0.114488 | 5.966 | 189 |
| bed | dxr | controlled | 11.562 | 2178.7 | 903.7 | 0.110683 | 6.023 | 231 |
| bed | vk | paired | 7.750 | 5129.1 | 1750.1 | 0.475801 | 7.158 | 201 |
| bed | vk | controlled | 7.623 | 5245.8 | 1710.5 | 0.472045 | 7.020 | 329 |

| scene | API | patch | prior contrast | prior error | new contrast | new error |
|---|---|---|---:|---:|---:|---:|
| room | dxr | sofa | 0.3934 | 4.4509 | 0.3218 | 4.4439 |
| room | dxr | floor | 0.2481 | 3.4846 | 0.2625 | 3.3462 |
| room | vk | sofa | 0.6413 | 3.8199 | 0.6338 | 3.8500 |
| room | vk | floor | 0.0833 | 11.9994 | 0.0828 | 11.9782 |
| bed | dxr | sheet | 0.2144 | 1.4018 | 0.2147 | 1.3896 |
| bed | dxr | floor | 0.4668 | 2.5849 | 0.4718 | 2.5186 |
| bed | dxr | wardrobe | 0.0967 | 2.3494 | 0.0977 | 2.2984 |
| bed | vk | sheet | 0.4654 | 1.9736 | 0.4652 | 1.9562 |
| bed | vk | floor | 0.5019 | 3.5097 | 0.4988 | 3.5070 |
| bed | vk | wardrobe | 0.4095 | 3.5759 | 0.4020 | 3.5764 |

| scene | API | flat pixels | flat high-band RMSE before / after | GPU time saved |
|---|---|---:|---|---:|
| room | DXR | 803057 | 1.798 / 1.707 | 5.42% |
| room | VK | 704607 | 1.699 / 1.550 | 4.94% |
| bed | DXR | 802872 | 1.904 / 1.849 | 4.66% |
| bed | VK | 614839 | 2.155 / 1.943 | 2.26% |

Flat mask: absolute reference center minus four-neighbor mean below
one display code in mean RGB, border excluded. Measure the error in
that difference against the same reference, using archived PNGs.
This is a spatial noise proxy, not multi-seed variance. Smoothing
can help this metric while losing detail (Grey DXR sofa contrast
fell 18%). Bright residuals increased in three cases, especially
Bedroom VK. Bedroom DXR display RMSE increased despite lower linear
error. Bedroom VK process time rose 2.27%, and the small GPU timing
difference is within run variability. Keep opt-in.

Recompile with RT_DISABLE_SHADOW_WITNESS=1, leaving the rest on.
PFM RGB matched exactly on all four comparisons. Separate DXR stats
build (omit --no-stats) measured batch_shadow_rays for uncached and
cached runs. Grey 187984088 to 186347068 (1637020 saved, 0.87%),
Bedroom 230184539 to 227821648 (2362891 saved, 1.03%). Same PFM
hash and pixel-pass count per scene. No VK query counter. A cache
test costs a triangle fetch and arithmetic. These counts do not
measure a standalone cache speedup.

tests/shadow_witness.cpp passed with clang++ -std=c++17 -O2.
tests/active_queue.py --shadow-cv --filter detail-denoise matched
compact and masked runs (96031 DXR, 85412 VK, empty 71048).
Single seed, tuned scenes, no full suite, CPU renderer, Mitsuba or
other GPU validation.

## Sharing primary shadow candidates across pixel and pass boundaries

--shared-shadow implies --shadow-cv and --detail-denoise. Set --gpu-mean
and --adaptive-error as for the detail path. Sharing is local to one
stationary camera batch (Vulkan resident frames or DXR batch passes).
Pass zero initializes all slots without reading. Do not carry history
into a new animation frame with changed scene or camera.

Use the original screen pixel after queue unpacking. Starting with
pass one, only pixels with (x XOR y XOR pass) even may publish. A
publisher tries the previous candidate of an adjacent pixel, swapping
horizontal and vertical pairs every two passes. A nonpublisher can try
its own prior candidate. A missing neighbor yields no hint. Both read
only nonpublisher slots. Converged pixels may retain older hints:
every reuse still tests the new finite ray against the actual opaque
blocker, with the exclusions and numerical limits in the preceding
section. Reuse does not propagate a Boolean visibility decision.
The existing dispatch barriers separate passes. No extra dispatch or
allocation: use the spare z of DXR resolve scratch and w of Vulkan
queue scratch. Final resolve can overwrite these after the last trace.

For the combined mode, reduce central smoothing, increase albedo
detail gain, guard the ceiling for lifted dark pixels and tighten
suppression for isolated peaks lacking support from nearby pixels.
Allow earlier adaptive stops. The updated computational-finance-cg
rr_robust_policy_study.jl highlights the variance cost of large
survivor weights. Keep the previous roulette probabilities here.
Compare via grey_moments.py --shared-shadow in place of --shadow-cv,
with the same references, LED scene, camera, display and guard settings
as above. Windows Release, RTX 4070 Ti, 1920x1080, ABBA twice, median
of four launches per mode.

| scene | API | mode | passes | process ms | GPU ms | linear RMSE | display RMSE | bright |
|---|---|---|---:|---:|---:|---:|---:|---:|
| room | dxr | controlled | 11.059 | 2061.0 | 983.0 | 0.013775 | 6.175 | 21 |
| room | dxr | shared | 10.700 | 1976.7 | 953.3 | 0.013841 | 6.277 | 19 |
| room | vk | controlled | 7.593 | 2960.5 | 1131.2 | 0.024017 | 10.772 | 45 |
| room | vk | shared | 7.471 | 2932.0 | 1100.6 | 0.024076 | 10.883 | 39 |
| bed | dxr | controlled | 11.562 | 2269.3 | 871.5 | 0.110683 | 6.023 | 231 |
| bed | dxr | shared | 10.932 | 2231.8 | 837.7 | 0.112538 | 6.170 | 210 |
| bed | vk | controlled | 7.623 | 5709.4 | 1532.8 | 0.472045 | 7.020 | 329 |
| bed | vk | shared | 7.370 | 5226.1 | 1459.4 | 0.472836 | 7.243 | 267 |

| scene | API | patch | prior contrast | prior error | new contrast | new error |
|---|---|---|---:|---:|---:|---:|
| room | dxr | sofa | 0.3218 | 4.4439 | 0.3794 | 4.4679 |
| room | dxr | floor | 0.2625 | 3.3462 | 0.2669 | 3.4374 |
| room | vk | sofa | 0.6338 | 3.8500 | 0.6854 | 3.8414 |
| room | vk | floor | 0.0828 | 11.9782 | 0.0803 | 12.0217 |
| bed | dxr | sheet | 0.2147 | 1.3896 | 0.2253 | 1.4292 |
| bed | dxr | floor | 0.4718 | 2.5186 | 0.5003 | 2.6058 |
| bed | dxr | wardrobe | 0.0977 | 2.2984 | 0.1110 | 2.3407 |
| bed | vk | sheet | 0.4652 | 1.9562 | 0.4944 | 1.9982 |
| bed | vk | floor | 0.4988 | 3.5070 | 0.5313 | 3.5558 |
| bed | vk | wardrobe | 0.4020 | 3.5764 | 0.4383 | 3.5615 |

Median GPU time fell 3.02%, 2.71%, 3.88%, 4.79% respectively, with
some variation between trials. This includes the new stopping policy
and is not the isolated benefit of sharing. Sofa aligned contrast rose
17.9% DXR and 8.1% VK. Display outliers (+64 mean RGB) fell in all
four conditions. Positive linear luminance residual RMS changed from
0.004412 to 0.004457, 0.003631 to 0.003573, 0.068681 to 0.068198,
0.055727 to 0.056425 respectively. Flat high-band RMSE rose from
1.707 to 1.835, 1.550 to 1.709, 1.849 to 1.988, 1.943 to 2.204.
This is a tradeoff. Both linear and display RMSE rose for all scenes.
Keep opt-in. Single seed, same tuning scenes, no full suite, other
GPUs, animated scenes, CPU renderer or Mitsuba rerun.

Compile with RT_LOCAL_WITNESS_ONLY=1 to disable only cross-pixel and
cross-pass lookup. The four PFM RGB arrays were identical with and
without sharing. DXR stats variants (omit --no-stats) had identical
PFM hashes and pixel passes per scene. Grey batch_shadow_rays fell
180140115 to 179134234 (1005881 fewer, 0.56%), Bedroom 214404841 to
212933522 (1471319 fewer, 0.69%). No VK query count collected.
tests/shadow_witness.cpp passed the checkerboard ownership and bounds
checks including singleton axes and odd sizes. tests/active_queue.py
--shared-shadow --filter detail-denoise matched compact and masked
runs (95357 DXR, 84583 VK, 71048 empty each).

## Frequency bands, two shadow candidates and camera reprojection

--band-shadow includes --shared-shadow. The static comparison is
grey_moments.py --band-shadow with the same references, GPU, scenes,
adaptive settings and ABBA protocol as above (RTX 4070 Ti, Windows
Release, 1920x1080, four process and GPU times per mode). Compare
within these runs, not across sessions. The new mode adjusts several
things at once:

* Gather albedo differences inside the one-pixel ring separately
  from the rest of the accepted footprint. A fine band that persists
  relative to the outer band favors the center. Smooth regions take
  stronger diffuse and glossy filtering. The DXR jittered weave tag
  overrides the classifier. This is a two-scale spatial heuristic,
  not an FFT. High-frequency albedo can also be noise. The mode
  increases early stopping and limits isolated peak amplification.
* Each invocation can test a second distinct opaque blocker after
  the first candidate fails. New hardware hits move the former first
  candidate into the second slot. The common checkerboard still
  exchanges one ID per pixel. No extra storage plane for stills.
* Optionally pass --previous-camera EX EY EZ TX TY TZ to the renderer
  with --band-shadow --gpu-mean --adaptive-error T and multiple passes.
  Supply the previous eye and target in scene coordinates. Up vector
  and horizontal FOV are unchanged. Static geometry and pinhole camera
  only. A separate GPU dispatch traces the previous view once (full
  primary rays on VK), storing two blocker IDs and primary range in
  one extra 16-byte plane plus four pose vectors. This is 33,177,664
  bytes at full HD. Barrier before camera change. Project the current
  world hit into the old view, reject behind-camera, offscreen and
  range disagreement of 2% or more. Only seed the first pass. Every
  candidate is intersected with the current segment again. Do not
  blend color or carry adaptive means over the camera cut.
  This is a two-pose experiment. It builds its own prior view each
  invocation, not a persistent animation renderer. The static timing
  table excludes this optional preparation.

A final four-neighbor high-band pass shrinks residuals only on
consistent depth, normals, material and radiance, skipping tagged
weave and borders. Vulkan folds this into publication. DXR uses one
extra dispatch and UAV barrier, publishing into the original mean
plane after all reads complete. No extra readback. Without this
step Grey flat high-band RMSE was 1.867 DXR and 1.740 Vulkan.

| scene | API | mode | passes | process ms | GPU ms | linear RMSE | display RMSE | bright |
|---|---|---|---:|---:|---:|---:|---:|---:|
| room | dxr | shared | 10.700 | 2068.8 | 1008.9 | 0.013841 | 6.277 | 19 |
| room | dxr | band | 10.275 | 2049.5 | 974.4 | 0.013902 | 6.295 | 20 |
| room | vk | shared | 7.471 | 3304.6 | 1196.8 | 0.024076 | 10.883 | 39 |
| room | vk | band | 7.334 | 3285.6 | 1176.8 | 0.024095 | 10.885 | 43 |
| bed | dxr | shared | 10.932 | 2340.6 | 890.5 | 0.112538 | 6.170 | 210 |
| bed | dxr | band | 10.069 | 2326.0 | 861.2 | 0.112277 | 6.259 | 213 |
| bed | vk | shared | 7.370 | 6032.3 | 1718.8 | 0.472836 | 7.243 | 267 |
| bed | vk | band | 6.941 | 5769.2 | 1611.3 | 0.472677 | 7.313 | 319 |

| scene | API | patch | prior contrast | prior error | new contrast | new error |
|---|---|---|---:|---:|---:|---:|
| room | dxr | sofa | 0.3794 | 4.4679 | 0.4068 | 4.5154 |
| room | dxr | floor | 0.2669 | 3.4374 | 0.2584 | 3.3152 |
| room | vk | sofa | 0.6854 | 3.8414 | 0.6726 | 3.8330 |
| room | vk | floor | 0.0803 | 12.0217 | 0.0725 | 11.9794 |
| bed | dxr | sheet | 0.2253 | 1.4292 | 0.2217 | 1.3581 |
| bed | dxr | floor | 0.5003 | 2.6058 | 0.4939 | 2.5343 |
| bed | dxr | wardrobe | 0.1110 | 2.3407 | 0.1065 | 2.1533 |
| bed | vk | sheet | 0.4944 | 1.9982 | 0.4800 | 1.9465 |
| bed | vk | floor | 0.5313 | 3.5558 | 0.5222 | 3.5106 |
| bed | vk | wardrobe | 0.4383 | 3.5615 | 0.4295 | 3.5265 |

| scene | API | flat high-band RMSE prior / new | median GPU time saved |
|---|---|---|---:|
| room | DXR | 1.835 / 1.750 | 3.42% |
| room | VK | 1.709 / 1.569 | 1.67% |
| bed | DXR | 1.988 / 1.881 | 3.29% |
| bed | VK | 2.204 / 2.062 | 6.25% |

All flat errors fell but display RMSE and bright counts increased.
Sofa aligned contrast rose 7.2% DXR and fell 1.9% VK. Other materials
can soften, notably VK floor. Speed results combine changes, including
a reduction in pixel passes. Small timing differences overlap trial
variation. Single seed, tuned on both scenes. Keep opt-in.

Camera test: add 0.12 to eye X and 0.04 to target Z for the prior
pose. Current-view PFMs matched the runs without history on both
APIs and scenes. Including the previous-view dispatch, single GPU
observations in table order were 963.1, 1147.5, 873.1, 1576.8 ms,
not a motion speed comparison. DXR stats builds with RT_NO_REPROJECT=1
versus reprojection enabled (same prior dispatch and all other settings)
gave 171343396 shadow queries either way on Grey and 193100197 to
192865340 on Bedroom (234857 fewer). Recomputing the entire previous
view solely for these savings is unlikely to pay off. No VK counts.

In DXR stats runs, RT_ONE_WITNESS=1 versus two candidates gave
171920354 to 171343396 queries on Grey and 194030742 to 193100197
on Bedroom. Final PFMs matched byte for byte on DXR and Vulkan.
Checked tests/shadow_witness.cpp and tests/active_queue.py
--band-shadow --filter detail-denoise (mask vs compact, changed pose).
No CPU renderer, Mitsuba or animation comparison here.

### Primary visibility crossover

Replay the Vulkan band command above with --direct-mode full-ray
or hybrid in ABBA order. Hybrid uses raster visibility and ray-plane
reconstruction with edge fallback. Both retain RT secondary transport.
GPU ms in order were 1132.5/1222.6/1201.4/1116.8 on Grey and
1292.6/1623.6/1624.5/1145.3 on Bedroom. Two samples per mode only.
Full-ray vs hybrid display MAE (ACES x3, 8 bit) was 0.173 and 0.047,
with 91.14% and 97.80% of RGB pixels identical. Max channel difference
exceeded 8 on 0.161% and 0.097% of pixels. Linear RMSE between
modes was 0.00246 and 0.03393. These are differences, not errors
against ground truth. Prefer testing reuse of a static visibility
buffer across identical camera samples before expanding raster work.
Invalidate on jitter, lens, pose or geometry changes. Measure raster
cost separately and inspect edges before selecting a default.

## Static visibility reuse and screen-guided reflection

Use grey_moments.py --screen-reuse to compare --band-shadow (A)
and --screen-reuse (B). Requires fixed pinhole GPU mean, adaptive
passes, no previous camera and Vulkan hybrid primary visibility.
The new option includes band mode. Defaults unchanged.

Vulkan rasterizes the G-buffer once per resident batch, reducing nine
raster passes to one. Edge and invalid-plane RT fallbacks remain.
DXR jitter changes primary directions. Store first-pass visible plane
n.X=1 in eye-relative coordinates and radial depth in one float4 per
pixel (31.64 MiB at 1080p). Later primary rays use 1.01/(n.d) as a
tentative upper bound. No surface shading or radiance is copied.

Both paths project up to six exponentially spaced points on eligible
first reflections. Two-level radial Hi-Z reduces visited 2x2 cells
on demand, then tests the projected pixel in the depth interval.
This is a sparse SSR hit proposal, not a full mip pyramid or screen
color lookup. Verify the closest hit by tracing to the proposed limit.
Retry without the bound on a miss. Offscreen and uncertain samples
use ordinary RT. A false positive can cost an extra query. This
does not eliminate a ray per accepted reflection. Static views only.

Windows Release RTX 4070 Ti, same 1920x1080 band commands as above,
DXR 16 passes x 4, Vulkan 9 frames, ABBA twice. GPU medians in ms.
All four screen outputs per case matched the paired baseline PFM
byte for byte. This tests parity at one seed, not physical accuracy.

| scene | API | A | B | GPU time change |
|---|---|---:|---:|---:|
| Grey | VK | 1054.43 | 1005.05 | -4.68% |
| Bedroom | VK | 1412.59 | 1018.37 | -27.91% |
| Grey | DXR | 994.36 | 1018.74 | +2.45% |
| Bedroom | DXR | 850.61 | 885.16 | +4.06% |

Grey VK baseline ranged from 694 to 1063 ms. Small changes overlap
run variation. These are combined results, no isolated SSR speedup
claim. DXR still verifies jittered visibility and incurs extra traffic.
Keep opt-in. Discarded an early DXR run during shader rebuild and
recompiled default, checker and no-stats variants before comparison.
tests/active_queue.py --screen-reuse --filter detail-denoise passed
on both APIs (107x83 mixed and empty). tests/shadow_witness.cpp
checks depth crossing, tile rejection, offscreen and singleton axes.
No moving camera, full suite, CPU renderer or Mitsuba comparison.

Reviewed camera-research optics invariant tests and nuclear-transport
Exp189 tail correction. Neither changes the visibility algorithm.

## Hybrid indirect cache, sparse shadow map and three-level depth

Use grey_moments.py --hybrid-cache to compare --screen-reuse (A)
against --hybrid-cache (B). For isolation, choose exactly one of
--radiance-cache, --hybrid-shadow-map, --hierarchical-z instead of B.
Each includes A. Fixed camera and scene within one GPU mean batch.
New modes remain opt-in.

* Screen-space radiance cache: keep indirect RGB after first direct
  lighting, with a fourth word for validity or count. DXR requires
  all samples through eight passes to hit the same diffuse face.
  Replay on matching diffuse hits on zero-based passes 8,10,12,14
  of 16. Vulkan averages fresh diffuse tails on a fixed primary,
  skipping coated finishes. Replay on passes 6 and 8 of 9. Both
  require cached luminance below 0.15 in scene units. Direct light
  stays fresh. No replay on primary mirrors or glass. Cache estimates
  exclude replay, but adaptive statistics still see correlated samples.
  Expect possible early convergence and brightness selection bias.
  At most 4 of 16 or 2 of 9 continuation passes saved per eligible
  sample in these runs. No world-space or inter-camera persistence.
* Sparse shadow map: clear on pass zero. On pass one use atomic min
  over sampled shadow blockers keyed by light and octahedral direction
  from the sampled emitter. Pack logarithmic light-relative distance
  and 24-bit triangle/face ID. Up to 65,536 slots. Ignore large IDs.
  Later passes re-intersect the stored primitive on the actual finite
  segment before rejecting light. Depth alone never proves visibility.
  Collisions, finite area lights and non-nearest hits can reduce reuse.
* Three radial depth levels: pass one reduces immutable first-pass
  depths to a 4x4 min/max plane, read starting at pass two. Descend
  to 2x2 and then a single pixel on demand. RT still verifies the
  shortened interval and retries missed candidates. No host readback
  of cache data. At 1080p the combined additional logical allocations
  are 33,177,600 bytes for radiance, 2,073,600 for depth and 262,144
  (DXR) or 1,048,576 (VK) for shadow records including padding.

RTX 4070 Ti, Windows Release, 1920x1080, same input commands, seeds,
adaptive thresholds and high-sample references as the band experiment.
ABBA twice, four GPU dispatch/workload times per mode. Display MAE
compares A with B (ACES x3, 8-bit). Both RMSE columns compare A/B
against their API's existing high-sample render.

| scene | API | A / B ms | change | display MAE | linear RMSE | display RMSE |
|---|---|---|---:|---:|---|---|
| Grey | DXR | 735.29 / 659.36 | -10.33% | 0.554 | 0.013902 / 0.013953 | 6.295 / 6.378 |
| Grey | VK | 672.53 / 624.90 | -7.08% | 0.396 | 0.024095 / 0.024093 | 10.885 / 10.901 |
| Bedroom | DXR | 699.53 / 706.70 | +1.02% | 0.180 | 0.112277 / 0.112349 | 6.259 / 6.311 |
| Bedroom | VK | 815.22 / 758.22 | -6.99% | 0.430 | 0.472677 / 0.473023 | 7.313 / 7.562 |

One additional full-HD run per single feature on each scene/API:
shadow map and hierarchy individually matched A byte for byte, and
radiance-only matched B. This does not isolate speedups. Significant
timing drift (Grey DXR A 647–821 ms) limits attribution. Bedroom VK
had 0.66% of pixels differing by more than 8 in any displayed channel,
and the largest reference RMSE increase. No default change.
Odd 107x83 active_queue.py --hybrid-cache --filter detail-denoise
matched mask and compact on both APIs, mixed and empty. C++17
shadow_witness passed. No animation, full suite or Mitsuba run.

## World-space diffuse reservoirs and variance-guided refresh

Run grey_moments.py --world-gi for a paired comparison with
--hybrid-cache. Optional --previous-camera EX EY EZ TX TY TZ adds
one prior-view dispatch for the world mode only. Camera up and FOV
stay fixed. Static scene, pinhole, GPU mean, adaptive beauty only.
Modes are alternatives: world GI keeps band shadow reuse and the VK
static G-buffer. It replaces the hybrid cache policy, including its
sparse shadow map and 4x4 hierarchy. DXR uses regular primary queries.
These are whole-mode comparisons, not isolated ReSTIR speedups.

The cache stores world-space receiver and second vertex positions
indexed by the previous view. For each current diffuse point, project
to that view and try the corresponding sample and a horizontal
neighbor. Require the same receiver face, same facing side, a nearby
point (at most 1.5% of link length and a depth-scaled pixel radius),
diffuse second hit and a fresh unobstructed segment. Reject grazing
and back-side changes. Shift the contribution by the second surface
solid-angle Jacobian and receiver cosine ratio. Reject a combined
ratio outside [0.8,1.25]. Each valid old reservoir represents one
proposal after normalization. This is a limited ReSTIR GI variant:
local albedo and returning radiance are assumed constant, no full
BSDF/MIS reevaluation, no unbiasedness claim. Contributions already
include path sampling weights. Resample proportional to positive
luminance and normalize the winner by total weight / (count times
winner luminance). Blend 1/8 of this estimate into the fresh mean
only when reusing indirect lighting. Direct lighting remains fresh.

Track Welford RGB squared error and count for fresh continuations
only. Require at least six, luminance <= 0.15, and zero-based pass
>=7 DXR or >=5 VK. Normalize estimated squared error of the mean
by max(0.0009, squared RGB mean length). Below 0.065 refresh every
fourth pass. Below 0.22 DXR or 0.65 VK refresh every other pass.
Trace above that. Adaptive beauty statistics still see correlated
inputs. Thresholding introduces selection bias and rare emitters
can be missed. No reuse across moving geometry, arbitrary cuts or
separate processes. Previous view is reconstructed each invocation,
not a persistent scene-wide probe grid. Current moments/reservoir
cost 3 float4 planes (94.92 MiB at 1080p). Optional history adds
three more planes and 64 bytes. No history readback.

Windows Release, RTX 4070 Ti. Same 1080p inputs, seed, references
and caps as hybrid cache. A = hybrid cache, B = world GI without
prior. ABBA twice, median GPU workload in ms. C = B with a prior
pose offset from current by eye X -0.12 on Grey or +0.12 on Bedroom
and target Z +0.04 on both. One C observation including preparation,
not a timing comparison. Display RGB MAE uses ACES x3, 8 bit.
RMSE compares to the existing high-sample reference per API.

| scene | API | A / B ms | GPU change | C ms | MAE A:B / B:C | display RMSE A / B / C | linear RMSE A / B / C |
|---|---|---|---:|---:|---|---|---|
| Grey | DXR | 856.56 / 853.34 | -0.38% | 943.14 | 0.5724 / 0.0024 | 6.378 / 6.532 / 6.532 | 0.013953 / 0.014005 / 0.014005 |
| Grey | VK | 767.33 / 792.76 | +3.31% | 515.21 | 0.1865 / 0.0049 | 10.901 / 10.978 / 10.975 | 0.024093 / 0.024111 / 0.024111 |
| Bedroom | DXR | 840.05 / 828.48 | -1.38% | 899.18 | 0.1194 / 0.0016 | 6.311 / 6.336 / 6.336 | 0.112349 / 0.112356 / 0.112355 |
| Bedroom | VK | 827.86 / 863.14 | +4.26% | 1098.18 | 0.1426 / 0.0105 | 7.562 / 7.645 / 7.656 | 0.473023 / 0.472979 / 0.472975 |

The small DXR reductions overlap run variation. VK regressed.
Do not infer a motion speedup from C: Grey VK workload changed
sharply between runs. All B display RMSE values rose. Across A:B,
0.16–0.37% of pixels differ by more than eight in any channel.
Keep the option experimental. Earlier first reuse on VK pass 4
increased Bedroom display RMSE to 8.158. Earlier DXR pass 5 on
Grey reached 6.728. Both were rejected. Grey prior X +0.12 gave
no observable reuse in a pilot, motivating the opposite direction.
Changing the sign tests an overlapping pose, not a general camera path.

tests/active_queue.py --world-gi --filter detail-denoise on 107x83
passed for both APIs. Mask and compact results matched for mixed
and empty frames. A reversed prior matched cold start byte for byte.
No long motion sequence, full suite, CPU renderer or Mitsuba run.

## Compact GI and persistent diffuse history

Replace --world-gi with --compact-gi in the preceding GPU experiment.
Keep --gpu-mean --compact-active --detail-denoise. No default changes.
Each group partitions surviving pixels by a roughness proxy using two
16-bit counters in one atomic word. Both streams share one indirect
dispatch. Quiet direct pixels can skip the pilot filter. Dark diffuse
tails with at least eight fresh samples and low estimated relative
variance refresh at least once per six active passes.

Two half4 records share one plane. Statistics, IDs and positions retain
32 bits. Values beyond 65504 or live counts above 2048 reset the packed
record. Current GI storage drops from 48 to 32 bytes/pixel (94.92 to
63.28 MiB at 1080p). Prior views or export allocate two additional
48-byte/pixel banks with 64 bytes of camera data each. Total GI allocation
then rises to 253.13 MiB versus 189.84 MiB with one old history bank.
These numbers exclude staging and all other render targets.

Repeat --previous-camera EX EY EZ TX TY TZ oldest first, or load
--gi-load prior.rgi. Use --gi-save next.rgi to export the current first
pass including eligible reconnected winners. Load and save can be chained.
The file stores visible world-space receivers and secondary vertices,
not a complete scene atlas. Disocclusion can drop history. Only use trusted
local caches. Header checks cover API, dimensions, face and sample counts
and scene text excluding camera lines. A checksum checks payload integrity.
Delete history after external asset, lens, integrator or lighting changes.
Vulkan file mode uses host-coherent storage, DXR uses staging. Disk mode
is excluded from dispatch comparisons.

The diffuse ReSTIR GI experiment reevaluates Lambertian tint and cosine,
transforms proposal density by the solid-angle Jacobian, and weights
the old candidate with a balance heuristic against the local proposal.
Local mass remains one. Rejection, clipping and self-normalization make
this biased. No glossy/transmission MIS or moving geometry support.
Reviewed camera-research defocus disk and wavelet-render-research
illuminant updates in docs/sources.json. Neither changes this estimator.


Windows Release, RTX 4070 Ti, 1920x1080. DXR 16 passes x 4 spp,
seed 42, depth 10, RR 4, threshold 0.18. Vulkan 9 resident frames,
2 area samples, 2 indirect paths, 3 bounces, threshold 0.26.
A = world GI, B = compact GI. ABBA twice, median GPU ms per API.
C = B with two extra prior poses, one run including generation.
Second prior eye X offset -0.12 Grey or +0.12 Bedroom and target Z
offset +0.04. First prior shifts that eye another +0.015 in X.
MAE uses ACES x3 RGB8. RMSE uses existing per-API high-sample references.

| Scene | API | A / B ms | time change | C ms | MAE A:B / B:C | display RMSE A / B | linear RMSE A / B |
|---|---|---|---:|---:|---|---|---|
| Grey | DXR | 1166.44 / 1162.84 | -0.31% | 1395.46 | 0.1489 / 0.0027 | 6.532 / 6.577 | 0.0140053 / 0.0140219 |
| Grey | VK | 1090.73 / 1079.42 | -1.04% | 1374.73 | 0.0593 / 0.0051 | 10.978 / 10.935 | 0.0241110 / 0.0241049 |
| Bedroom | DXR | 1143.53 / 1134.12 | -0.82% | 1348.79 | 0.0130 / 0.0020 | 6.336 / 6.348 | 0.1123557 / 0.1123561 |
| Bedroom | VK | 1022.00 / 1031.67 | +0.95% | 1341.82 | 0.0637 / 0.0078 | 7.645 / 7.598 | 0.4729790 / 0.4729523 |

Timing ranges overlap. Bedroom Vulkan slowed in both runs (earlier
build +1.12%). DXR reference errors rose slightly. Up to 0.173%
of pixels changed by more than eight in any channel. Keep opt-in.
No animation stability, full suite, CPU or Mitsuba validation.


Both APIs passed tests/active_queue.py --compact-gi --filter detail-denoise
on 107x83 including mask/queue parity, reversed camera, chained export
and damaged file rejection. All four full-HD saves left linear RGB
unchanged. Reloading the same view changed linear RGB by RMSE 0.0000142
to 0.0004111 relative to cold B. All values were finite.

## Directional compact GI

Use --compact-gi as above. Rebuild .rgi files after changing shaders.
The compact path now handles single-lobe GGX and ideal mirror/glass
receivers in addition to diffuse ones. No extra storage plane. A GGX
winner stores RGB f*cos and negative proposal PDF. For solid-angle
Jacobian J, the candidate gain is J*(f*cos)new/(f*cos)old and effective
mass is 2/(1 + J*pNew/pOld). Reject gains or density ratios outside
(0.8,1.25), grazing, tiny and occluded candidates. This is still
self-normalized and biased. Layered closures have no new GGX estimator.

For delta events preserve the sampled Fresnel branch including its
transport weight. The spatial Jacobian for a diffuse proposal does not
apply. Only reconnect the same receiver and incident direction within
1e-6 scene units and 1e-6 direction-vector distance, with visibility
checked on the outgoing side. Otherwise trace fresh paths. Within the
view, replay the pixel reservoir only after 12 fresh observations with
low energy and variance on even passes. This can miss rare highlights.
No manifold shifts through moving glass or rough transmission.

Check primitive, squared distance, orientation and MIS validity before
occlusion. Compare variance numerators with scaled bounds, avoiding
division. Quiet converged pixels can bypass the pilot filter under a
stricter threshold for specular and indirect paths. DXR can reuse a
low-error diffuse prefix at pass indices four and six with at least
16 fresh samples. The no-statistics, static-view DXR specialization
removes prior-view and export branches. The two plain and textured
variants are selected only for the matching base shaders without file
I/O or prior poses. A normal shader handles the other combinations.
The fixed-view textured DXIL falls from 207520 bytes to 194416 bytes.
This includes compiling out counters. Size is not a timing estimate.
The initial version without these last scheduling changes increased
Grey DXR time from 1098.44 to 1138.91 ms and Bedroom DXR from 1128.70
to 1147.39 ms. A decrease in pixel passes alone does not imply speedup.
Reviewed nuclear-transport-research Exp190 on zero mass and second
moments. No change to path roulette or reference normalization.

tests/active_queue.py --compact-gi --filter detail-denoise checks
actual GGX reflected and glass transmitted positions in exported
reservoirs on the mixed film. Also verifies compact vs mask parity,
reversed camera, save/load and damaged file rejection on both APIs.


Same Windows Release RTX 4070 Ti scenes and sampling as above, 1920x1080.
A = 3b3eadd compact GI. B = directional compact GI. Both use
--compact-active --detail-denoise. DXR uses --no-stats. ABBA twice,
median GPU dispatch/workload times, excludes setup and disk. Vulkan
timing ranges overlap. DXR B matched the new generic shader exactly
on both linear films. A matched all four previous compact films.
Generic DXR alone measured 1202.43 to 1223.59 and 1148.01 to 1166.09 ms
in a separate comparison. The gain depends on static specialization.
C includes generation of the two prior views described above, one run.

| Scene | API | A / B ms | reduction | C ms | RGB8 MAE / edge MAE | linear relative L2 | display reference RMSE A / B | linear reference RMSE A / B |
|---|---|---|---:|---:|---|---|---|---|
| Grey | DXR | 1191.78 / 1067.84 | 10.40% | 1438.96 | 0.1457 / 0.1852 | 0.2064% | 6.577 / 6.617 | 0.0140219 / 0.0140283 |
| Grey | VK | 1056.28 / 1040.62 | 1.48% | 1380.68 | 0.0659 / 0.1185 | 0.1377% | 10.935 / 10.970 | 0.0241049 / 0.0241203 |
| Bedroom | DXR | 1148.97 / 1022.50 | 11.01% | 1382.89 | 0.0166 / 0.1520 | 0.0280% | 6.348 / 6.384 | 0.1123561 / 0.1123591 |
| Bedroom | VK | 1136.90 / 1080.17 | 4.99% | 1368.44 | 0.0057 / 0.0719 | 0.0308% | 7.598 / 7.622 | 0.4729523 / 0.4729657 |

ACES x3. Edge = horizontal step over 20 in any reference A display
channel. All films finite. Display reference RMSE rose under 1% but
increased in every case. At most 0.079% of pixels differed by more
than eight in any channel. Keep experimental. No long motion test,
full suite, CPU or Mitsuba comparison in this pass.

## Automatic scene specialization

SceneFeatures conservatively unions all declared material kinds, finishes,
contact/detail flags, measured emitter profiles, triangle lights, environment
maps, opacity and the medium flag. Unused materials may inhibit optimization.
--no-scene-specialization keeps the previous shader policy for A/B tests.

DXR uses the existing fixed-view compact GI path with --no-stats, default
camera/path flags and uniform emitter selection. Six build-time DXIL files
(782028 bytes total on this build) cover base and textured versions of
.surface (HDR environment, finishes, detail or photometry), .plain (no
such features), and .opaque (also no ideal mirror or glass). The first
profile keeps the environment texture and measured light distribution.
All three remove unused sampler modes. Other combinations, including
volume, opacity, prior views and .rgi I/O keep the previous dispatch path.
Check scene_features, scene_profile and shader_bytes in the PFM sidecar.

Vulkan uses SPIR-V specialization IDs 80 through 83 for feature mask,
light count, sample count and path flags. Prior poses and GI export retain
dynamic path flags because the history bank can change within one submission.
The probe continues to reject participating media and opacity maps.
No volume integrator was added. Pipeline creation and driver compilation
can dominate short runs. Only GPU dispatch/workload time is compared below.

Reproduce with experiments/aesthetic/grey_moments.py --scene-specialization
using the two inputs above and the corresponding build and reference
files. Windows Release RTX 4070 Ti, 1920x1080, ABBA twice, four GPU
measurements per mode. DXR 16 passes of 4 spp, seed 42, depth 10,
RR 4, threshold 0.18. Vulkan 9 frames, 2 area samples, 2 paths,
3 bounces, threshold 0.26. Both use compact GI, active queue and detail
denoise. The reference for equality is the previous compact result,
not an independent physical ground truth.


| Scene | API | Generic ms | Specialized ms | GPU time reduction | Evaluated pixel passes, both |
|---|---|---:|---:|---:|---:|
| Grey | DXR | 1123.04 | 996.05 | 11.31% | 20689221 |
| Grey | Vulkan | 1410.39 | 1372.74 | 2.67% | 15124054 |
| Bedroom | DXR | 1216.67 | 1139.77 | 6.32% | 20860867 |
| Bedroom | Vulkan | 1434.63 | 1287.18 | 10.28% | 14358782 |

The saved A/B linear RGB arrays matched each other and the preceding
bcdeb1d images exactly in all four cases. ACES x3 RGB8 differences
were zero. DXIL bytes went from 194416 to 163264 (Grey, .surface)
and 121076 (Bedroom, .plain). Vulkan used eight and two lights
respectively. Vulkan timings overlap considerably. An earlier run
gave reductions of 1.30% and 7.39%. Do not extrapolate to latency
of a single invocation. Grey DXR's first specialized process took
11.20 seconds including setup, later invocations 2.41 to 2.52 seconds.

Both APIs passed tests/active_queue.py --compact-gi --filter detail-denoise
including matched geometry with layered, plain glass and opaque materials,
generic parity, empty queues and persistence. Six extra DXIL variants
and both Vulkan triangle layouts compiled. Compact Vulkan triangle
layout was compile-only. No CPU, Mitsuba, full-suite or volumetric
benchmark. Reviewed nuclear-transport-research Exp192 on sampling seed
replication. No change to seeds or estimator in this specialization.

## Persistent pipeline cache

Pass --pipeline-cache-dir DIR to reuse native driver data between
invocations. Use a trusted private local directory. --no-pipeline-cache
overrides it. Without a directory no application cache is used. Each
entry is limited to 64 MiB. Old entries are disposable, with no automatic
eviction. The header and checksum detect accidental damage only.

DXR caches the primary inline compute PSO by DXIL, root signature,
adapter ID and driver version when available. Other PSOs and raygen
state objects are unchanged. Vulkan keeps independent raster and compute
caches keyed by shader modules, dimensions (raster), specialization
constants (compute), device, driver and pipeline cache UUID. A seeded
creation can still compile internally. A failed seed falls back to
ordinary creation. Avoid extracting a second copy on warm Vulkan loads.

Same RTX 4070 Ti and 1080p compact GI settings as the previous section.
Each row used seven separate processes in order cold, off, warm, warm,
off, off, warm. Cold starts with an empty application directory. Driver
caches were not cleared. Times in ms are host pipeline preparation,
including application cache I/O, from DXR pso_ms and the sum of Vulkan
vk_raster_ms and vk_compute_ms. Vulkan module loading precedes these timers.
Off and warm are medians of three. Driver payload bytes exclude headers.

| Scene | API | Empty directory | Off | Seeded | Payload bytes |
|---|---|---:|---:|---:|---:|
| Grey | DXR | 141.151 | 126.621 | 126.779 | 363818 |
| Grey | Vulkan | 16.891 | 1.875 | 2.383 | 384756 |
| Bedroom | DXR | 88.007 | 87.009 | 86.696 | 256234 |
| Bedroom | Vulkan | 17.208 | 3.839 | 3.273 | 363388 |

All 28 PFM files compared byte-for-byte equal to the previous full-HD
results. No consistent preparation win over the driver cache alone.
Keep opt-in. A first version re-exported Vulkan data even on warm runs
(Grey 3.675 ms seeded vs 2.564 ms off). The final opt-in build was
rechecked with existing seeds. tests/pipeline_cache.py checks persistence,
disabled writes, corruption, truncation and a blocked directory. Full
suite and other GPUs were not tested. Reviewed camera spectral self-test
and nuclear transport Exp193. Neither affects pipeline reuse.

## Material scheduling on static compact GI

Build with RT_BUILD_MATERIAL_SER=ON for optional raygen libraries. DXR used
RT_MATERIAL_SER_SDK_DIR pointing to unpacked Agility SDK 620, DXC lib_6_9
and an OPTIONS22 hardware reorder check. Vulkan used SDK 1.4.341.1,
KHR ray tracing pipeline and NV invocation reorder with a hardware hint.
Use --compact-gi --compact-active --detail-denoise with --material-wavefront
and optionally --material-ser. Use --no-stats on DXR, full triangle data
and scene specialization on the Vulkan hybrid probe. No camera history or Light Mix.

This is a tiled wavefront front end. Each 8x8 selector packs up to 64 paths
into four byte counters for diffuse/other, GGX, mirror and transmission.
DXR predicts the class from the prior primary sample, Vulkan reads the G-buffer.
Random sequences stay keyed to the original pixel. Subsequent bounces remain
inline, without global per-bounce queues. SER uses five material ID bits at the
first scattered hit. A full film raygen launch checks the active count, so
these measurements include pipeline and launch differences, not isolated SER cost.

RTX 4070 Ti, 621.47, Windows Release, 1920x1080. DXR 16 x 4, seed 42,
depth 10, RR 4, submit 4, compact mesh, GPU mean, adaptive error .18.
Vulkan ray-plane, no visibility export, ambiguous edges allowed, 9 resident
frames, 2 area and 2 indirect samples, 3 bounces, threshold .26.
Order (base, queue, queue+SER, queue, base) twice. GPU medians in ms
(dispatch for DXR, workload for Vulkan), last linear HDR relative L2 and
pixels differing by >8 in any channel after ACES at exposure 3 for queue+SER.

| Scene/API | Base | Queue | Queue+SER | Relative L2 | >8 |
|---|---:|---:|---:|---:|---:|
| Grey DXR |929.91|899.82|2345.80|1.54e-5|0|
| Bedroom DXR |1165.72|1128.87|2581.87|0|0|
| Grey Vulkan |1319.76|1437.27|1863.36|1.55e-4|2|
| Bedroom Vulkan |1262.80|1242.23|1564.44|1.57e-5|13|

All queue-only images equal the corresponding baseline and previous specialized
PFM exactly. No general speedup established. Bedroom Vulkan final queue/base
pair took 4040/4478 ms vs earlier 1156–1330 ms. Even the restricted SER path
lost on both scenes, so both scheduling switches stay opt-in. No CPU or
Mitsuba rerun. Reviewed radial warp, packed DP and queueing updates in the
source list, none imported for this experiment.

## Per-bounce path queues and ShaderLab finishes

Experimental static beauty path, separate from the production compact GI and
SER variants. Run rt_dxr scene.rt result.pfm 8 42 4 --compact-mesh --no-stats
--path-wave. For the NRI Vulkan probe use the normal G-buffer shaders with
--position-mode ray-plane --direct-shadow nri_hybrid_direct_shadow.comp.spv result.pfm
--no-visibility --allow-ambiguous-edges --area-samples 1 --indirect-bounces 3
--indirect-samples 8 --path-wave. CMake generates the .wave companion shaders.
Use --path-wave-sort instead to force sorting. Test with tests/path_wave.py
and the executable path, adding --shaders <directory> for Vulkan.

Three compute pipelines run for every path vertex. Intersect writes hit
attributes, classify-and-shade generates the continuation and up to one NEE
request per hit, visibility accumulates the accepted contribution. DXR uses
separate DXIL objects and Vulkan specialization constant 84. Keys use the
original pixel, sample and depth. One 64-lane block owns 64 contiguous IDs,
including a masked tail. Four byte counters compact jobs locally. When all
64 survive and >=60 share a class, the automatic mode stores a single
identity marker. Otherwise it writes the classified IDs. Ray storage remains
pixel-indexed. Empty blocks return early but dispatch dimensions stay fixed.
No global scan or host counter readback.

The two hit float4 planes become shadow origin/distance and direction after
shading. The hit ID list also becomes the shadow list after a group barrier.
The eight FP32/bitcast planes including accumulation cost 128 B/pixel vs
160 B with separate hit and shadow rays, saving 66,355,200 bytes at full HD.
This is lossless lifetime reuse, not a reduction in all memory traffic.
The last vertex uses direct light only. Earlier vertices combine one uniform
area light sample and a BSDF sample using power MIS. GGX uses visible normals.
The pinhole prototype omits the production adaptive filter, temporal reuse,
fine surface details, and AOV/Light Mix outputs. It uses geometric normals,
a Schlick glass approximation and single-scatter GGX. It does not replicate
the production random sequences.

ShaderLab redirects to [GraphicsLab](https://github.com/lagmajin/GraphicsLab/blob/a0864abcf6f21ec7225782149f6eb34ae5820370/shaders/lib/layered_bsdf.hlsli).
For surface-optics layered-wood the base uses its reciprocal coatAzimuth form
with k = 0.16 (1 - alpha), a heuristic replacing the walk tables. Grain
modulates roughness and two anisotropic interfaces. Fiber-sheen uses two
orthogonal Charlie responses mixed 68/32 and a reciprocal weave term.
These weights are artistic, not fitted measurements. Both proposals evaluate
the same material response. Camera Airy validation and the finance RR
multi-seed study were reviewed separately. No new RR rule was adopted.

Windows Release, RTX 4070 Ti 621.47, 1920x1080. GPU milliseconds, DXR
dispatch or Vulkan workload, median of two (base, forced, auto, auto,
forced, base). Base omits the experimental flag. Each uses 4 vertices.
DXR traces 8 camera paths at seed 42. Vulkan base uses a raster primary
and 8 indirect samples with one center sample per area light, while the new
path traces 8 jittered camera rays with one random emitter per non-delta hit.
Results measure whole modes and are not a pure scheduler ablation against base.
The last two columns compare auto to base (linear HDR relative L2 and
8-bit channel MAE, ACES exposure 3).

| Scene/API | Base | Forced | Auto | Rel L2 | MAE |
|---|---:|---:|---:|---:|---:|
| Grey DXR |144.84|257.28|267.96|0.4564|17.16|
| Grey Vulkan |462.73|1123.48|1046.25|0.5169|16.55|
| Bedroom DXR |158.31|444.53|421.24|0.1233|22.52|
| Bedroom Vulkan |593.01|1192.12|1117.85|0.1277|29.92|

Forced vs auto was identical in linear HDR across all four tests. The
automatic policy changed GPU time by +4.1%, -6.9%, -5.2%, -6.2% respectively.
Timing spread was large (Bedroom Vulkan auto 1026–1209 ms). Keep opt-in.
Linear differences against base include sample noise and estimator changes.
Before MIS, Bedroom DXR peak channel reached 2162 at 8 spp. The final
MIS + visible-normal build reached 203. This is not an isolated MIS test.
The first Vulkan trial lacked triangle indices for single-sample area
lights, fixed before these measurements.

Separate 32 spp look comparisons use the new tracer on both sides. Grey
toggles surface-optics on SofaBSDF, FloorBSDF and TableWoodBSDF. Bedroom
changes BlanketsBSDF and BedsheetsBSDF from diffuse to fabric 0.5 and
WoodFloorBSDF and WoodFurnitureBSDF to varnish 0.26 with the corresponding
surface-optics tags. Original scene files unchanged. Bright coat noise is
still visible. Odd 97x65 regression checked continuation depth and forced vs
auto on both APIs on the same GPU. No CPU, Mitsuba or full suite rerun.

## Whole-film queues, compressed continuations and adaptive path resolve

These are independent opt-in additions to the static path-wave experiment.
All switches imply --path-wave, on both DXR and the NRI Vulkan probe.

* --path-global packs all live paths into whole-film lists. Groups reserve
  contiguous ranges with one global atomic per nonempty stream. The three
  components of the existing index plane independently carry material,
  shadow and next-bounce IDs. Random dimensions use the original pixel.
  Each sample and vertex gets three 16-byte records initialized to
  (0,0,1,1) for item count and dispatch XYZ. DXR copies one record before
  ExecuteIndirect, using its item count capped to one command. Vulkan reads
  XYZ directly with vkCmdDispatchIndirect. Empty queues launch zero groups,
  but Vulkan still records an indirect dispatch. The camera launch remains
  full size. DXR supports up to 65535 groups of 64 pixels in one dimension
  and one draw. Vulkan checks the device group and storage limits.
* --path-half packs secondary RGB throughput and the delta flag as FP16,
  clamping nonnegative weights to 65504. Position and MIS density stay FP32.
  Secondary directions and hit normals use two 16-bit octahedral coordinates.
  Primary direction and surface normal stay FP32. The initial weight and PDF
  are implicit. Shadow weight reuses the former throughput plane, saving
  16 B/pixel (31.64 MiB at 1080p). Full storage 128 to 112 B/pixel, or
  176 to 160 with adaptive history, excluding dispatch records. Normal packing
  alone saves no additional allocation. Nonlinear path changes at silhouettes
  and specular surfaces remain possible.
* --path-optics uses a 25% anisotropic GGX upper coat proposal mixed with
  75% cosine for layered-wood, with matching directional PDFs for both MIS
  branches. Reflections below the horizon have zero weight. Fiber-sheen keeps
  directional first scattering and approximates subsequent scattering by a
  geometric series with 32% return probability and RGB absorption. This is a
  local approximation, not spatial random-walk cloth. Requires surface-optics
  tags. The original Bedroom has none.
* --path-adaptive retires completed samples through the existing Welford
  updateMoments at relative tolerance 0.18. A separate final pass retires the
  last sample. A second pass runs the shared 5x5 adaptiveResolve using first
  sample geometric normal and depth. This is the unsplit guided denoiser.
  Frozen pixels stop contributing rays. A full-film check still runs per
  camera sample. Early stopping can miss rare highlights. No temporal, neural
  or split-lobe filters are enabled by this option.

Reproduction uses the preceding path-wave commands, replacing --path-wave
with --path-global and adding the desired flags. Run tests/path_wave.py with
each executable (Vulkan also needs --shaders). The odd-sized test includes
a camera facing away from all geometry, continuation depth, global vs local,
finish changes, compression and adaptive filtering.

Windows Release, RTX 4070 Ti 621.47, 1920x1080, four vertices, maximum
eight samples. Grey LED optics and original Bedroom. GPU ms per single run
in column order, not medians. DXR dispatch, Vulkan workload. Each column
after Global adds one feature to Global, except All, which adds all three.

| Scene/API | Local | Global | Half | Optics | Adaptive | All |
|---|---:|---:|---:|---:|---:|---:|
| Grey DXR |297.45|321.60|334.36|359.60|328.19|309.77|
| Grey Vulkan |1330.29|1257.64|1228.81|1117.28|1000.74|1133.31|
| Bedroom DXR |402.34|479.49|432.31|508.50|409.92|385.31|
| Bedroom Vulkan |1177.51|1048.41|1023.01|1114.93|1138.89|957.62|

Global and Local matched exactly in all four linear HDR films. The table
below uses an independent DXR local 64 spp seed 212860928 reference (a
proxy for Vulkan, and a different cloth model on Grey). Linear RGB MAE,
except the last two columns measuring compression against Local at 8 spp.

| Scene/API | Local vs 64 | All vs 64 | Half vs Local | Max absolute difference |
|---|---:|---:|---:|---:|
| Grey DXR |0.019256|0.011318|0.000142|23.47|
| Grey Vulkan |0.019443|0.011442|0.000095|25.03|
| Bedroom DXR |0.169114|0.101092|0.000810|71.25|
| Bedroom Vulkan |0.169542|0.101311|0.000637|71.31|

Earlier primary direction quantization increased Grey DXR compression MAE
to 0.000817 and Bedroom DXR to 0.005596, so retain primary precision.
The denoiser accounts for most MAE improvement. Bright peaks and texture
contrast can also be lost. No stable speedup claim, defaults unchanged.
No full suite, CPU or Mitsuba rerun.

## Neural and split Wavefront resolve

Add --path-neural and/or --path-split to --path-global --path-half
--path-optics --path-adaptive. The neural option enables adaptive resolve.
Both run inside the final GPU pass. No extra readback. Defaults unchanged.

The edge model from experiments/renderer-performance/neural_filter.md
uses 8 inputs, 12 ReLU units and a 3-way softmax over center, 3x3 and
5x5 log color filters. Export the 147 FP32 parameters with
`python experiments/renderer-performance/export_path_model.py edge.npy include/path_model.inc`.
Training used Grey 8 and independent 64 spp DXR without path optics,
2000 steps, --edge-weight 15. Bedroom was inspected during tuning.

Split mode adds two float4 planes (63.28 MiB at full HD). Primary
coat and sheen shares are evaluated separately for shadow and continuation
directions and packed as RGB8 into spare state lanes. Mirror, dielectric
and conductor contributions use the view-dependent filter. Diffuse uses
albedo demodulation with a 0.055 floor and center remodulation.
Matte pairs restore 24% of relative albedo difference capped at +/-4%.
Normal and depth guide edges, roughness controls reflection support.
One model evaluation per pixel, fixed weights without neural inference.
Log filtering is biased and can dull highlights. No temporal or AOV filtering.

Windows Release RTX 4070 Ti driver 621.47, 1920x1080, four vertices.
DXR gpu_dispatch_ms and Vulkan workload_ms within each API, separate
process runs in order base8, combined6, combined8, combined6, base8.
Means for repeated cases. Adaptive sample caps. Linear RGB MAE versus
DXR global FP32 optics 64 spp seed 212860928 for both APIs.

|scene/API|base8 ms|combined6 ms|combined8 ms|base8 MAE|combined6 MAE|combined8 MAE|
|---|---:|---:|---:|---:|---:|---:|
|Grey DXR|218.75|200.82|254.79|.010169|.008713|.008413|
|Grey Vulkan|728.66|576.63|672.19|.010274|.008862|.008548|
|Bedroom DXR|263.70|212.42|283.49|.101092|.094654|.087192|
|Bedroom Vulkan|907.10|775.96|977.49|.101311|.094856|.087458|

Savings depend on lowering the cap. Grey DXR combined6 ranged from
167 to 234 ms. Same-cap inference generally cost time. ACES exposure 3
display RGB MAE fell from 8.58 to 6.70 on Grey DXR and 10.86 to 9.35
on Bedroom DXR. For mean display channels clipped at ROI p99,
subtract four-neighbor mean and project onto the reference residual
(dot divided by reference squared norm). Grey sofa (1510,746,240,52)
rose .078 to .179 DXR and .084 to .181 Vulkan. Bedroom floor
(1400,1010,280,60) went .070 to .071 and .070 to .074 respectively.
This noisy proxy does not establish full weave recovery. Bedroom has
no explicit textile/wood tags. CPU, Mitsuba and full suite not rerun.
tests/path_wave.py --check-model passed on both GPU paths with maximum
absolute standalone inference difference 9.54e-6 versus NumPy.

## Reusing log features in split Wavefront resolve

Experimental shader define WF_PRECOMPUTE_LOG=1 for RT_PATH_WAVE
(DXC and glslang, set on the shader compiler command line).
Keep --path-global --path-half --path-optics --path-adaptive --path-split
--path-neural. No new allocation or dispatch. After the last sample,
including retired pixels, overwrite the dead origin plane with log
reflection RGB and log-color luminance, and the specular accumulator
with linear diffuse. The existing inter-dispatch barrier is required.
Diffuse remodulation remains dependent on the center pixel.

At full 5x5 support the three RGB log evaluations per pair become
two per input plus one per pair, 75 to 27 per output on average.
This ignores misses, rejected neighbors and compiler transformations.
It adds two float4 stores per pixel (63.28 MiB at 1080p).
No consistent gain, so leave the optimization opt-in.

Same hardware, references and metrics as above. Baseline 3538138.
Timings below are for the isolated shader experiment before wrapping
it in a build switch. Order old6, cached6, cached5, cached6, old6,
cached6. Means in ms, 5 spp only one observation. Compare only within API.

|Scene/API|old6|cached6|cached5|linear MAE 6 / 5|display MAE 6 / 5|
|---|---:|---:|---:|---:|---:|
|Grey DXR|183.82|188.80|159.80|.008713 / .008972|6.70 / 6.89|
|Grey Vulkan|610.82|598.91|569.75|.008862 / .009098|6.79 / 6.98|
|Bedroom DXR|217.56|241.40|165.69|.094654 / .100684|9.35 / 10.00|
|Bedroom Vulkan|609.60|626.85|501.39|.094856 / .100854|9.36 / 10.01|

Old6 versus cached6 required zero absolute error. All four saved
linear RGB pairs passed, including edges. At 5 spp sofa projection
changed .179 to .182 DXR and .181 to .184 Vulkan, Bedroom floor
.071 to .069 and .074 to .071. Use 5 for preview only. Bedroom DXR
cached6 varied from 193.77 to 279.13 ms. No stable speedup claim.
No animation, alpha, CPU, full suite or Mitsuba validation.

## Shared tile split resolve at six samples

Wavefront split filtering now uses one 8x8 output group per 12x12
clamped input tile for dimensions divisible by eight. Other extents,
neural-only filtering, WF_LINEAR_FILTER and WF_PRECOMPUTE_LOG retain
linear dispatch indexing. No new dispatch or full-frame allocation.
Each group stages log specular and log RGB luminance, linear diffuse,
normal/depth and albedo/roughness. A group barrier precedes any miss
return. Diffuse remodulation and log encoding still depend on the center.

For 64 active pixels with full 5x5 support, four distinct float4 fields
per tap give 6400 logical neighborhood reads versus 576 cooperative
loads (102400 to 9216 bytes, 91% fewer). Excludes separate center and
moment loads, assumes repeated mean access coalesced by compiler.
Adds 9 KiB shared memory per group, shared reads and a barrier. Not a
DRAM bandwidth measurement. Early rejects, misses, cache hits and lower
occupancy reduce or reverse the gain.

RTX 4070 Ti driver 621.47, Release DXC cs_6_5 and Vulkan 1.2 glslang,
same settings as the previous comparison, 1920x1080, 6 spp cap,
--path-global --path-half --path-optics --path-adaptive --path-split
--path-neural. Compare 2810212 to tiled, no guide or precomputed planes.
GPU render timings in ms (DXR dispatch, Vulkan workload), old/new/new/old
in separate processes. Excludes scene setup. All final PFM files matched
the corresponding baseline byte for byte, including all border pixels.
Absolute and relative RGB error zero. ACES exposure 3. The sofa and floor
detail projections and errors against the 64 spp reference are unchanged.

|Scene/API|Old render|Tiled render|Change in elapsed time|
|---|---:|---:|---:|
|Grey DXR|171.52|171.16|-0.2%|
|Grey Vulkan|530.42|541.74|+2.1%|
|Bedroom DXR|221.33|220.14|-0.5%|
|Bedroom Vulkan|699.78|654.78|-6.4%|

For a filter microbenchmark, local instrumentation moved the start
timestamp to immediately before pass 1 of the adaptive final dispatches.
Repeat only that dispatch and its existing barrier 48 times, then divide
elapsed GPU time by 48. No feedback from plane zero. Vulkan includes
one amortized output copy dispatch. Four process measurements per
variant, two from development and two from the final ABBA comparison.
The timing hosts are temporary and not part of the shipping binaries.

|Scene/API|Old mean ms|Tiled mean ms|Old median ms|Tiled median ms|
|---|---:|---:|---:|---:|
|Grey DXR|.8247|.7761|.8877|.8199|
|Grey Vulkan|1.1488|.9706|1.2011|1.0553|
|Bedroom DXR|.9361|.8707|.9406|.8693|
|Bedroom Vulkan|1.1549|1.1556|1.2234|1.1220|

Bedroom Vulkan tiled ranged .835 to 1.543 ms. The median improved
but the mean was flat. Repeated dispatches measure warm steady state.
The filter accounts for much less than 1% of these render times.
Full-render variation is larger than the expected savings. No evidence
for a reliable full-render speedup. tests/path_wave.py --check-model
passed for both APIs including 8x8, 96x64 and 97x65. No full suite,
CPU, Mitsuba, motion or alpha comparison.
