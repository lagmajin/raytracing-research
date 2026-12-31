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

## Camera update cost

RTX 4070 Ti on Windows, Release, 2 samples requested, depth 4, no guides,
progressive display off. Engine wall time from render request to linear RGB,
including conversion, synchronization, readback and IPC, excluding Tk and PNG.
Fixed yaw sequence 0, 1, -1, 2, -2, 0 degrees. Median of the five updates
after startup. Same harness before (2ad2529) and after. All six frames in
each row had identical concatenated float32 RGB SHA-256 before and after.
Returning to zero reproduced the first frame exactly.

| Backend | Source | Previous ms | Shared buffer + session reuse ms |
|---|---|---:|---:|
| DXR | Kitchen | 90.12 | 32.85 |
| DXR | Junkshop | 125.46 | 85.26 |
| Vulkan | Kitchen | 560.31 | 163.57 |
| Vulkan | Junkshop | 157.23 | 79.82 |
| DXR | Blender fixture | 574.07 | 0.93 |
| Vulkan | Blender fixture | 652.78 | 1.64 |

Interiors were 1920x1080. The packed-texture hair fixture was only 192x108.
Its savings mainly reflect avoiding repeated Blender startup. One run per
configuration, baseline first. Vulkan Junkshop had one baseline outlier
of 2197 ms. These are not isolated shader timings or stable FPS estimates.
The mapped path still reads back GPU memory. Set shared=False in the engine
options to test PFM transport with reuse retained.

## Direct display from VRAM

The Windows resident Beauty session exports a D3D12 resource or Vulkan
opaque Win32 buffer. CUDA snapshots RGB before the next render can overwrite
the film. Exposure, Reinhard and sRGB encoding run in CUDA into a mapped
OpenGL pixel unpack buffer. GL uploads the texture from that buffer.
This removes the full-frame device-to-host download (31.64 MiB of RGBA32F at
1080p) but retains GPU copies, a frame-ready handshake, synchronization and
a device snapshot per queued update. Saving and validation still read pixels.
A display failure can fall back to CPU display with a status message.

Run from the root after Release builds on Windows with NVIDIA CUDA and OpenGL.

    python -m apps.ray_studio.check_present out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt

RTX 4070 Ti driver 621.47, 1920x1080, seed 42, depth 4, 2 spp per view,
one warm-up then median of five camera updates per mode, host first.
Render includes IPC and delivery to the client. Total includes display
(Tk PhotoImage or GL swap and finish), measured independently by wall clock
in a nearly transparent test window. No loading, file export, display scanout
or full UI event polling. One series, sensitive to system load.

| Backend | Scene | Host render ms | GPU delivery ms | Host total ms | Direct total ms |
|---|---|---:|---:|---:|---:|
| DXR | Kitchen | 56.48 | 12.67 | 242.50 | 13.71 |
| DXR | Junkshop | 88.90 | 71.59 | 216.83 | 72.64 |
| Vulkan | Kitchen | 261.61 | 13.35 | 426.11 | 16.65 |
| Vulkan | Junkshop | 80.06 | 57.62 | 212.90 | 58.71 |

Vulkan Kitchen host delivery was unusually slow. Do not extrapolate this
ratio to shader execution. Outside timing, all 24 paired linear frames matched
exactly. Full-size GL framebuffer vs CPU display transform differed by at most
one RGB8 level. Resized previews use GL filtering instead of Pillow Lanczos.
GUI smoke checks covered progressive updates, cancellation, camera reset and
PNG/EXR export on both APIs at 960x570.

Related reading included NVIDIA [simpleGL](https://github.com/NVIDIA/cuda-samples/blob/master/cpp/5_Domain_Specific/simpleGL/simpleGL.cu)
and Pikulsky's [SVGF memory layout study](https://jcgt.org/published/0015/01/02/paper.pdf).
No external code was imported. A separate layout experiment compared four
byte stores against a single uchar4 output in the display kernel, not SVGF
itself. CUDA events, 1080p random RGB in [0,10), 20 alternating batches of
40 launches after two warmups, 0.038144 vs 0.037796 ms median with identical
bytes. No change adopted given the small difference.

## Progressive viewport update after d34a8cf

The former PBO upload described above was replaced with direct CUDA surface
writes to a registered GL texture. This removes one explicit RGBA8 copy per
display (7.91 MiB at 1080p). Separate nonblocking CUDA streams handle film
snapshots and display. Events defer freeing display inputs and surface handles.
The worker still waits for the film read before allowing the renderer to
overwrite it. GL map/unmap and swap can also wait. Standard progressive RGB
unpacking and running mean are fused after the first batch. Studio already
accumulates in the renderer. The UI checks for direct frames every 2 ms
instead of 12 ms and drains queued events without another timer interval.

Tested with the same RTX 4070 Ti and Release binaries. These timings include
Tk GUI scheduling and four 1 spp updates per pose, unlike the previous 2 spp
test. Depth 4, 1920x1080, warm-up at 0 degrees, median of yaw 1,-1,2,-2,0,
near-transparent 2300x1200 window, wall time through final glFinish. Baseline
first, one sequence each. Middle column retains hide/show on render start.
Final keeps the previous surface mapped where possible.

| API | Scene | d34a8cf ms | Intermediate ms | Final ms |
|---|---|---:|---:|---:|
| DXR | Kitchen | 68.33 | 72.18 | 56.97 |
| DXR | Junkshop | 173.76 | 154.84 | 147.22 |
| Vulkan | Kitchen | 89.27 | 68.66 | 53.17 |
| Vulkan | Junkshop | 162.67 | 134.94 | 136.96 |

All 24 final linear RGB frames matched the earlier direct implementation
exactly. GL vs CPU display at native size differed by at most one RGB8 code.
Checks and reference IO outside timing. Scheduling noise and GPU load can
affect these short sequences. No isolated RT throughput or overlap claim.
To reproduce, use the same check_progressive.py in both revisions. Run first
with --record into an empty folder, then omit --record on the new revision.

    python apps/ray_studio/check_progressive.py out/refs out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt --record

References for independent implementation: [NVIDIA simpleSurfaceWrite](https://github.com/NVIDIA/cuda-samples/blob/master/cpp/0_Introduction/simpleSurfaceWrite/simpleSurfaceWrite.cu)
and [Pikulsky on GPU memory layout](https://jcgt.org/published/0015/01/02/paper.pdf).

## Two-slot GPU handoff

Optional Windows resident Beauty path. The shared output has two disjoint
RGBA32F ranges (+31.64 MiB at 1080p before allocation alignment).
The shading scratch and progressive accumulation remain ordered on one queue.
DXR alternates allocators and signals a shared D3D12 fence. Vulkan alternates
command buffers, fences and two exported binary semaphores with range-specific
ownership transfers. CUDA waits on the producer in its snapshot stream.
The worker submits the next batch before publishing the previous immutable
snapshot. Native per-batch timestamp reads are bypassed. Resource reuse,
completed snapshot publication, final drain and GL swap can still wait.
This is not a fully GPU-driven renderer. No isolated CPU stall or GPU
overlap percentage was measured.

Comparisons on the same RTX 4070 Ti, driver 621.47, Windows Release,
1920x1080, 4 x 1 spp, depth 4, seed 42. One warm-up and five timed poses
per mode, baseline first. Wall-clock medians in ms. GUI uses check_progressive
against 7aa2828. Worker uses check_ring on the new build with sharing off/on
and includes IPC and CUDA snapshots but no Tk or GL. The pose sequences differ
(degrees vs radians), so compare within a pair, not between tests.

| Backend | Scene | GUI old | GUI ring | Worker old | Worker ring |
|---|---|---:|---:|---:|---:|
| DXR | Kitchen | 51.24 | 51.40 | 25.96 | 22.64 |
| DXR | Junkshop | 145.36 | 147.40 | 138.03 | 143.06 |
| Vulkan | Kitchen | 51.00 | 58.52 | 31.80 | 32.17 |
| Vulkan | Junkshop | 135.44 | 129.80 | 140.97 | 122.59 |

Initial semaphore trial retaining native waits gave GUI medians 50.73,
152.21, 56.79 and 133.75 ms respectively. Short runs, no significance
claim. Default off because improvements were inconsistent. The final
24 GUI linear images and all 96 worker snapshots matched their respective
references exactly. GL vs CPU transform peak difference one RGB8 level.
Cancellation, camera changes and PNG/EXR smoke tested at 960x570, 16 spp.

    python apps/ray_studio/check_ring.py out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt

For check_progressive.py above, record with RAY_STUDIO_RING=0 and compare
with RAY_STUDIO_RING=1. References reviewed for independent implementation:
[NVIDIA D3D12](https://github.com/NVIDIA/cuda-samples/blob/master/cpp/5_Domain_Specific/simpleD3D12/simpleD3D12.cpp),
[NVIDIA Vulkan](https://github.com/NVIDIA/cuda-samples/blob/master/cpp/5_Domain_Specific/simpleVulkan/main.cpp)
and [Hybrid Parallel Rendering](https://www.ifi.uzh.ch/dam/jcr:ffffffff-eebf-adb0-0000-000005746973/HybridMultiGPU.pdf).

## Pipe, event queue and swap interval

Both native backends render into shared GPU memory. The Windows Tk client
uses the same CUDA/OpenGL presenter for both. With the two-slot ring, send
the first two commands together after checking both reuse events. Read both
submission IDs before invoking any cancellable callback. A four-batch view
needs three client writes instead of four. Later batches still guard each
slot. Configure the Beauty menu once per sequence, service queued work on Tk
idle, and poll an empty direct queue at 1 ms instead of 2 ms. This can raise
CPU wakeups. Request WGL interval zero if supported. This does not remove
CUDA/GL ownership synchronization and may allow tearing.

RTX 4070 Ti, Windows, same native Release builds, async ring on, depth 4,
1920x1080, four progressive 1 spp updates. Unchanged check_progressive.py,
one warm-up and median of five poses, GUI wall time through glFinish in ms.
Both clients checked against the same previously recorded 7aa2828 images.
Run order was new, previous client from 2a3fa8a, new with driver interval.
Use RAY_STUDIO_RING=1 and optionally RAY_STUDIO_SWAP_INTERVAL=driver.

| Backend | Scene | Previous | New, driver interval | New, interval 0 |
|---|---|---:|---:|---:|
| DXR | Kitchen | 52.59 | 55.83 | 29.84 |
| DXR | Junkshop | 162.35 | 170.04 | 156.43 |
| Vulkan | Kitchen | 59.54 | 63.61 | 42.98 |
| Vulkan | Junkshop | 145.10 | 142.83 | 143.10 |

Each complete run matched all 24 linear RGB references exactly. GL vs CPU
display differed by at most one 8-bit level. check_ring.py matched all 96
intermediate outputs. Camera reset, cancellation and PNG/EXR smoke passed.
The first baseline recording had a different Vulkan Kitchen image at all
six poses (first linear MSE 7.98 vs the earlier reference, 50.79 ms). A
separate profiling run also saw an unexpected single swap. Cause unresolved.
Do not compare those runs as equal quality. A separate input-disabled
Vulkan Kitchen probe verified the orbit and all four swaps per warm pose.
Median CPU time inside four swaps was 0.072 ms with driver settings and
0.094 ms at interval zero. The enclosing presentation calls took 1.49 and
1.72 ms. Neither measures queued GPU work or scanout. End-to-end gains
cannot be assigned to blocking inside SwapBuffers or faster ray traversal.
Short sequences and scheduling variance limit conclusions, especially
for Junkshop. The pipe and Tk changes alone showed no consistent speedup.

Reading: [The Remote Rendering Pipeline](https://diglib.eg.org/server/api/core/bitstreams/602d5490-7545-4061-a27c-8ed38834ca07/content)
and [GLFW WGL context handling](https://github.com/glfw/glfw/blob/master/src/wgl_context.c)
(zlib license, independent implementation).

## Native Windows presentation and the Kitchen discrepancy

The first Vulkan Kitchen baseline from the pipe experiment was reproduced
**exactly at all six poses**. With the original scene, 4 x 1 spp and depth 4,
set orbit to [yaw,0,zoom,0,0] at yaw 0,1,-1,2,-2,0. Starting at zoom 1,
multiply by 1/0.88 three times, giving 1.4674117205108945. At yaw 0 the
linear RGB MSE against that baseline fell from 7.9776535 to 6.5895925,
4.9935675 and finally zero. This is a changed camera distance. The original
input event was not logged. The previous harness changed only yaw, so a
wheel event on the nearly transparent Tk window could persist across poses.
The guard now disables user input, resets all five components and rejects
unexpected camera or cancellation state. No image thresholds were relaxed.

The optional DLL uses the CUDA device LUID to pick the same adapter. It
creates a new child HWND when switching window systems. CUDA writes a
pitch-aligned display buffer in device memory. A D3D12 direct queue copies
to a DXGI flip-discard back buffer, or Vulkan transfers to an acquired
Win32 swapchain image. Each Vulkan image owns its presentation semaphore.
The native API owns the display, not the tracer's accumulation memory.
There is still a CUDA stream wait and a native transfer fence per update.
This is not a zero-copy or CUDA-free path. Verification alone copies the
actual back buffer back to the shared allocation before presenting, then
downloads and compares against the CPU transform outside the timer.

References reviewed for the independent implementation include the
[Vulkan Guide](https://docs.vulkan.org/guide/latest/swapchain_semaphore_reuse.html),
[DXGI flip model](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/for-best-performance--use-dxgi-flip-model),
[Khronos swapchain samples](https://github.com/KhronosGroup/Vulkan-Samples/tree/main/samples/performance/swapchain_images)
(Apache 2.0) and the pipeline latency discussion in
[The Remote Rendering Pipeline](https://diglib.eg.org/server/api/core/bitstreams/602d5490-7545-4061-a27c-8ed38834ca07/content).

Use check_progressive.py --record with the GL presenter and ring on for a
trusted reference set. Run both orders against the same fixed reference.

    python apps/ray_studio/check_swapchain.py out/refs-7aa out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt
    python apps/ray_studio/check_swapchain.py out/refs-7aa out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt --gl-first

Windows, RTX 4070 Ti 621.47, Release, 1920x1080, depth 4, progressive
1 spp x 4, ring enabled. Input-disabled translucent Tk window, 2300x1200.
Wall time through GUI completion and GL finish or native transfer fence,
excluding first view and validation. No scanout measurement. Each entry
below is a median in ms of five camera updates. Pooled medians use all
ten warm timings per mode rounded to 0.01 ms before pooling.

| API and scene | GL / native, native first | GL / native, GL first | GL / native, pooled |
|---|---:|---:|---:|
| DXR Kitchen | 28.71 / 31.34 | 27.75 / 28.13 | 28.41 / 30.03 |
| DXR Junkshop | 149.53 / 150.62 | 150.80 / 150.85 | 150.25 / 150.74 |
| Vulkan Kitchen | 39.03 / 37.67 | 37.75 / 37.97 | 38.24 / 37.77 |
| Vulkan Junkshop | 139.31 / 136.73 | 134.95 / 132.61 | 135.97 / 134.52 |

The separate camera investigation was started near the end of the first
Vulkan Junkshop GL run, so potential GPU contention is a limitation.
All 96 linear frames including warm-ups matched the same references exactly.
Native and GL display outputs were within one RGB8 step of the CPU transform
at 1:1 scale. Also tested odd widths, resizing, switching APIs, 16 spp,
camera motion, stop/reset and PNG/EXR export. No general speedup established.
Leave native presentation opt-in. No claim about other adapters or HDR.

## Native compute display

Windows, RTX 4070 Ti, 621.47, Release. DXC compiles display.hlsl to DXIL
and SPIR-V embedded in the DLL. The viewport opens the shared film on the
renderer adapter by LUID. Rendering and presentation still use distinct
devices in separate processes, both on the selected API. The worker waits
for completion before buffer reuse. No host image transfer for display.
Export and validation explicitly download. There is still a GPU copy
to the swapchain. The single-buffer protocol trades overlap for simplicity.

At 1:1 the shader combines progressive averaging and exposure, Reinhard
mapping, sRGB encoding and BGRA8 packing. When shrinking a progressive
image, the complete mean must be visible before four encoded pixels are
interpolated, so a barrier separates two dispatches. Already accumulated
Studio frames bypass the mean. Redisplay never advances the sample count.
The initial DXR Kitchen run with precise float division differed from the
reference by up to 7.6293945e-6. Integer significand division with nearest
even rounding for ordinary non-power-of-two batch counts restored parity.
Tiny inputs and exceptional values retain hardware division. No general
bitwise guarantee for other devices or images.

Use the fixed GL reference set from the preceding section. Run both orders.

    python apps/ray_studio/check_compute.py out/refs-7aa out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt
    python apps/ray_studio/check_compute.py out/refs-7aa out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt --cuda-first

1920x1080, depth 4, four progressive 1 spp updates per pose, Tk 2300x1200,
nearly transparent window. Each cell gives CUDA ring then native compute
wall time in ms, both with native swapchains. Per order, discard initial
pose 0 and take five warm poses (yaw 1, -1, 2, -2, 0). Pool ten timings
per mode from logs rounded to 0.01 ms. Includes GUI scheduling, IPC, rendering
and presentation through job completion. Excludes verification, startup and
physical scanout. These are per-image medians, not GPU kernel durations.

| API / scene | Compute first | CUDA first | Pooled | Time change |
|---|---:|---:|---:|---:|
| DXR Kitchen | 28.68 / 28.29 | 29.35 / 28.92 | 28.800 / 28.515 | -1.0% |
| DXR Junkshop normal.rt | 144.15 / 141.20 | 148.61 / 147.49 | 147.705 / 144.090 | -2.4% |
| Vulkan Kitchen | 38.44 / 38.13 | 38.25 / 39.56 | 38.345 / 39.220 | +2.3% |
| Vulkan Junkshop normal.rt | 136.35 / 133.18 | 135.93 / 135.42 | 136.140 / 135.190 | -0.7% |

All 96 final linear images including warm-ups equalled their respective
per-API references. Swapchain verification on redisplay differed from CPU
encoding by at most one RGB8 level at 1:1. A separate CUDA-free smoke run
covered resize, camera motion, stop/reset and PNG/EXR export. Small changes
are sensitive to load and order, particularly Vulkan Kitchen. Keep opt-in.
No new sub1 method used (654c8c0, issue 22, project issue 97 unchanged).
Background on memory scheduling and compute queues, independently implemented
without importing external code: [JCGT](https://jcgt.org/published/0015/01/02/paper.pdf)
and [Microsoft sample](https://github.com/microsoft/DirectX-Graphics-Samples/blob/master/Samples/Desktop/D3D12nBodyGravity/src/D3D12nBodyGravity.cpp).

## Two-slot native display

The native compute path now queues two progressive batches together.
After the first renderer completion, the display device can consume slot
0 while the producer renders slot 1. A slot is refilled after its display
fence and before waiting for the next renderer reply. One batch has no
overlap opportunity. Cancellation drains the outstanding reply, preserving
slot parity across odd sample counts and camera resets. The application
still waits for the final display and has at most one speculative batch
after cancellation. Overlap is scheduled, not guaranteed by the hardware.
No skipped presents, changes to sample counts or presentation mode.

D3D12 reads one of two disjoint buffer ranges as an SRV and writes a
separate shared UAV for the mean. Vulkan transfers queue-family ownership
only for the active range and keeps the mean in the third plane. Both
keep the mean across swapchain recreation. Full HD logical linear film
storage rises from 63.28 to 94.92 MiB. This is a size calculation, not a
measurement of total VRAM. Rebuild both executables and the DLL together.

Background: [Khronos frame fences](https://github.com/KhronosGroup/Vulkan-Samples/blob/main/samples/api/hello_triangle_1_3/hello_triangle_1_3.cpp)
(Apache-2.0) and [HPG 2020 on late input sampling](https://research.nvidia.com/publication/2020-07_post-render-warp-late-input-sampling-improves-aiming-under-high-latency).
Keep the queue bounded to limit stale work. No external code imported,
no image warping, no input-to-photon claim.

Use the same scene files, fixed reference set and machine as above.
The first two runs call the unchanged check_compute.measure routine
in both orders. The third alternates ABBA and BAAB across the same five
warm poses in one resident process per API and scene. It checks linear
RGB after each timed render and leaves swapchain pixel checks to the
first two runs.

    python apps/ray_studio/check_overlap.py out/refs-7aa out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt
    python apps/ray_studio/check_overlap.py out/refs-7aa out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt --serial-first
    python apps/ray_studio/check_overlap.py out/refs-7aa out/interiors/kitchen/kitchen.rt out/interiors/studio/normal.rt --interleave

The initial prototype sent the next request on receipt of each renderer
reply. In ten warm trials per mode it changed elapsed time by +1.38%
(DXR Kitchen), +0.09% (DXR Junkshop), -2.10% (Vulkan Kitchen) and +0.87%
(Vulkan Junkshop). This mixed result motivated queuing the first two
requests together and refilling promptly after present.

Final schedule on RTX 4070 Ti, 621.47, 1920x1080 depth 4, 4 x 1 spp.
Medians in ms, serial / overlap. Each column has ten warm observations
per mode. Block runs pool the two orders. Interleaved request time sums
worker calls waiting for renderer replies, including pipe overhead and
render progress. It is neither CPU busy time nor a GPU timestamp.

| API / scene | Blocks wall | Interleaved wall | Interleaved request |
|---|---:|---:|---:|
| DXR Kitchen | 29.105 / 28.145 | 27.917 / 27.135 | 23.525 / 22.120 |
| DXR Junkshop | 147.195 / 148.095 | 141.844 / 144.975 | 138.210 / 139.732 |
| Vulkan Kitchen | 38.815 / 38.670 | 55.168 / 48.657 | 49.228 / 41.091 |
| Vulkan Junkshop | 130.575 / 132.430 | 135.536 / 136.277 | 131.326 / 131.236 |

Vulkan Kitchen block medians changed sign by order (38.52 / 40.26 and
38.89 / 37.65). The slower interleaved session cannot establish a stable
11.8% gain. These comparisons isolate scheduling within this build, not
the old DLL or CUDA. All 96 block and 96 interleaved linear results matched
the fixed references exactly. All 96 block display checks peaked at one
RGB8 step. Both backends also passed cancellation at each of five batches
followed by 3, 1, 2, 5 and 7 batch renders against serial results, plus the
16 spp GUI smoke checks. Enable overlap for viewport averaging within the
opt-in compute path. Keep preaveraged frames serial by default. Use
RAY_STUDIO_SERIAL_DISPLAY=0 or 1 for overlap or serial irrespective of scene.
Project issue 97 and sub1 issue 22 / 654c8c0 unchanged.

## Resident feedback

RTX 4070 Ti 621.47, Windows Release, 1920x1080. Kitchen kitchen.rt,
Classroom room.rt and Junkshop normal.rt. Four progressive one-sample
batches, depth 4, yaw from -0.02 to 0.02 radians, repeating five poses.
Native ComputeFilm swapchain, no CUDA. Two warmups per session.
Wall is Resident.draw through the final show call, not scanout or
full GUI latency. GPU sums view_done timestamps, excluding presentation.
Capture and WDDM dedicated memory queries are outside timing. Report the
renderer and viewer separately because shared allocations may overlap.
Sampling can miss peaks. Capture between draws can affect clocks.

### Scheduling only

Run python apps/ray_studio/bench_feedback.py with the three .rt paths.
One resident process per pair, alternating order on the same camera.
32 timed views per arm including exploration. Linear RGB exactly equal
for all 192 pairs. Baseline overlaps for standard and serializes for
preaveraged films. No extra trials are submitted by the controller.

|Scene/API|Wall median ms fixed / feedback|P95 ms|GPU median ms|Renderer / viewer MiB both|
|---|---|---|---|---|
|Kitchen DXR|22.97 / 23.06|24.27 / 24.16|20.83 / 20.76|844 / 137|
|Classroom DXR|19.97 / 19.85|22.19 / 22.01|17.74 / 17.62|301 / 137|
|Junkshop DXR|139.00 / 138.00|147.06 / 143.85|134.65 / 134.36|1213 / 137|
|Kitchen Vulkan|53.35 / 53.17|62.26 / 62.43|47.48 / 47.31|1407 / 154|
|Classroom Vulkan|46.70 / 46.36|63.76 / 64.36|42.25 / 42.48|772 / 154|
|Junkshop Vulkan|127.17 / 125.95|131.29 / 131.45|121.44 / 120.30|2919 / 154|

The standard Vulkan sessions each re-evaluated once, also on a
reverse-order repeat (96 more matching pairs). Reverse repeat wall
medians fixed / feedback were 54.94 / 56.49, 64.00 / 65.35 and
129.60 / 129.19 ms respectively. No repeatable gain from scheduling
alone. Keep feedback in opt-in Balanced. No synthetic contention or
claim of attributing clock changes to external processes.

### Raster lifetime

Run python apps/ray_studio/bench_live_ray.py with the same paths.
Production, Balanced, Balanced, Production sessions with 16 timed
views each. Compare linear RGB against the first five Production poses.
The --force-ray diagnostic removes rasterization on standard scenes as
a negative control. Peak linear RGB errors reached 46.50 on Kitchen
and 155 on Classroom, rejecting that shortcut. Their hybrid shader needs
the original primary visibility. Only the sample frame changes during
continue. Reuse the six read-only GENERAL images without repeating the
transfer-source transition. Always rebuild on a new camera sequence.
Studio Wavefront traces primary rays itself and uses dummy descriptors.

|Vulkan input|Wall median / P95 ms Production to Balanced|GPU median ms|Raster median ms|Renderer MiB|
|---|---|---|---|---|
|Kitchen|33.23 / 55.99 to 27.19 / 49.06|28.92 to 21.99|10.27 to 2.50|1407 to 1407|
|Classroom|46.15 / 63.85 to 39.98 / 61.44|42.00 to 35.20|8.36 to 1.61|772 to 772|
|Junkshop|125.07 / 130.66 to 107.60 / 116.39|119.46 to 103.59|18.13 to <0.001|2919 to 2748|

All 192 final frames matched their pose references exactly. Viewer 154 MiB.
[Per-view data](measurements/resident-feedback.csv). Candidate denotes feedback
in display trials, forced full-ray in check-live-ray, and Balanced in
check-live-final. Compare within each trial only. Different processes
can run at different clocks. No claim about GPU generations or long tails.

### Research check

Issue list unchanged through #138 and sub1 af717442 / #22. Extended the
existing #138 CPU gmm_pilot.cpp with binary16 storage emulation for finite
nonnegative parameters, double accumulation, 1024 trials, clang++ -O2
-std=c++17. Same MonteCarloGMM MIT source revision as studio-memory.md.
Four scalar components would take 24 instead of 96 bytes without padding.
At 32 spp max mean change was 0.001243 and normalized second moment
change 0.06406. At 512 spp these were 0.000632 and 0.02465. Weight
renormalization did not improve the worst mean change here. No GPU
storage, inference or renderer adoption. Missing rare peaks remain missing.
