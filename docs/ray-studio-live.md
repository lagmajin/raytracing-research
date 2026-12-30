# Ray Studio live rendering and layer capture

## Validation conditions

RTX 4070 Ti, Windows Release, depth 4, 1920 x 1080. Sources were local converted
Kitchen kitchen.rt and Junkshop normal.rt + normal.wfl. No per-scene exposure,
screen masks, native dial override or scene-name routing. The two backends
have different integrators for standard RT. In particular Vulkan uses hybrid
primary visibility and one area sample per batch, and its spp setting controls
indirect samples. The resident DXR standard path uses inline tracing. Disabling
residency selects the original global Wavefront path. Treat images as different
estimators. No equal-quality speedup is claimed.

Time in seconds from an engine request to a linear frame, including cold
startup, file handling and readback, excluding final PNG encoding and GUI
display. Single observations, four successive 4-sample batches. Studio uses
an adaptive upper bound. These are cumulative times, not GPU timestamps.

| Scene | Backend | 4 | 8 | 12 | 16 |
|---|---|---:|---:|---:|---:|
| Kitchen | DXR | 3.759 | 3.850 | 3.937 | 4.024 |
| Kitchen | Vulkan | 4.908 | 5.474 | 6.067 | 6.650 |
| Junkshop | DXR | 3.402 | 3.901 | 4.393 | 4.889 |
| Junkshop | Vulkan | 5.780 | 5.924 | 6.069 | 6.209 |

A separate 4-sample GUI test moved the camera by 2 degrees and restored it.
For each scene/backend pair the process ID stayed constant and maximum absolute
linear RGB difference on restoration was zero. The native accumulate command
starts at frame zero. Only continue advances the sequence, without accepting
a new pose or material. The next view begins from scratch. Batch display still
requires host readback. There is no zero-copy presentation claim.

## Single-pass capture

Standard RT uses the existing uniform-emitter transport matrix. Each emitter
primitive has a layer starting at light0, plus environment and remainder.
The application also sums across sources for diffuse, specular, reflection,
refraction, SSS, coat and visible AOVs. At 2 spp on Kitchen (4 lights), the
maximum absolute difference between the lobe sum and Beauty was 7.63e-6 DXR
and 3.81e-6 Vulkan. A separate standard guide render exports albedo and normal.
DXR uses denoise AOVs. Vulkan uses --surface-guides for the rasterized shading
normal and sampled surface color. These guides differ at edges and on glass.

Studio uses an optional local Wavefront shader variant. The selected light ID
travels in the otherwise unused shadow weight W channel. Each visible shadow
adds its attenuated contribution to the selected source and, for the first
bounce, the direct plane. Each pixel has a single owner per stage. Normalize
by the actual sample count. WFL numbering starts at light1, matching @1.
The first camera sample supplies tint and normal. Layers include direct and
bounced sampled lighting. Environment, visible emission and any other unassigned
terms remain in remainder. AOVs and light groups are alternative partitions,
so adding both would double count. Single-pass mode uses the raw linear mean,
not a spatially filtered beauty. Subtracting raw groups from a filtered image
produced negative residuals in development.

Junkshop at 4 spp had 17 nonzero light groups. Direct + bounced + remainder
reconstructed Beauty within 4.77e-7 DXR and 9.54e-7 Vulkan. The smallest residual
was -3.81e-6 and -7.63e-6 respectively. This checks consistency, not the accuracy
of every relit image. Per-source storage costs (17+3)*1920*1080*16 = 632.81 MiB
of extra GPU scratch plus matching readback and temporary file. The extra
allocation is capped at 1 GiB and device limits apply. No extra light tracing
passes are used. This layout does not provide a full per-light BSDF matrix.

Use check_gpu.py BACKEND SCENE for multi-emitter scenes with a visible change
under yaw. It checks session identity, new samples, pose reset, finite layers,
surface guides and reconstruction. Blender import was also exercised on a
192x108 Blender 4.3 scene with a packed color texture, two Curves groups and
one point light, exported as 32 triangles including panel faces. Tested on
CPU, DXR and Vulkan. This is separate from the two converted benchmark scenes.
