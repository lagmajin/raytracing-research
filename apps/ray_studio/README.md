# Ray Studio

[Blender camera and OCIO output, including the Junkshop comparison](../../docs/studio-blender-view.md)

Run from the repository root with Python 3 and Tk. Build rt_render (CPU), rt_dxr
(DXR) or rt_nri_vk_gbuffer_probe and its NRI shaders (Vulkan) first.

    python -m pip install numpy Pillow OpenEXR opencv-python
    python apps/ray_studio/main.py scenes/softbox_blocks.rt
    python apps/ray_studio/check.py
    python apps/ray_studio/check_gpu.py dxr
    python apps/ray_studio/check_gpu.py vulkan

The GUI uses build-hybrid-preview-dxr and build-hybrid-preview-vulkan, with build
as CPU fallback if the DXR Release directory is absent. Use trusted local assets.
The RT directory must be writable for temporary scene copies and backend caches.

1. Open a file and click Preview. Drag to orbit, right-drag to pan and scroll to dolly.
   During interaction a sampled point cloud represents supported shapes. Release to
   render at up to 480 pixels on the long axis. Reset view restores the source camera.
2. Keep GPU session retains one renderer process, pipelines and acceleration
   structures for repeated camera requests. Switching resolution (including
   Preview vs Render), geometry source, edits, backend or batch size reloads.
   Reopen after changing external textures or meshes on disk. Progressive
   accumulation uses equal batches (up to 64). Studio keeps adaptive moments
   on the GPU. Standard inline DXR/Vulkan vary seed/frame and average linear
   batches on the host. On Windows, displayed batches use shared host RGBA memory with a temporary
   PFM fallback. Repeated poses skip scene conversion while the session is valid.
   Drag during progressive rendering to replace the active camera request.
   Stop takes effect at the next batch boundary. External asset edits require
   reopening the scene. See [viewport measurements](../../docs/ray-studio-live.md#camera-update-cost).
   With residency off, the earlier GPU refinement mode rerenders prefixes.
   AOV capture is a separate final render. Drag feedback remains a point cloud.
3. Surface lists top-level materials after Preview. Edit the RT definition, Apply
   and render. Existing maps stay bound. This edits parameters, not node graphs.
4. Edit emissive material RGB or a numbered Studio light. Browse replaces the
   environment with a linear HDR/EXR/PFM on supported paths. The backend may
   reject unsupported inputs. OBJ and glTF also expose softbox and framing controls.
5. Enable Single-pass Light Mix + AOVs, Render, select a Layer, set three
   linear multipliers and click Apply layer gain. Repeat for other sources.
   View selects the mixed Beauty or an original layer. Save PNG applies
   Reinhard/sRGB. Save EXR preserves the linear mixed Beauty and original layers.
   [Modes, layout and measurements](../../docs/ray-studio-live.md).
   With single-pass off, Source selects the older paired estimate
   Light = 2*(full-half). Leave Source blank for resident beauty rendering.
6. Save project writes a .raystudio JSON file with absolute asset references,
   overrides, camera offsets, mix and render settings. Open it to restore. Keep
   the source assets in place. Pixel data and generated caches are not embedded.
7. Open a .blend with Blender on PATH or set RAY_STUDIO_PYTHON to a Python
   interpreter with bpy 4.3 (local out/bevel-env is also detected). Auto-execution
   is disabled. Imports the active perspective camera, evaluated viewport
   meshes, active UVs, supported linked BSDF, image, constant math and color
   mix nodes, world color/environment, and particle/Curves hair as tapered
   camera-facing ribbons. Area lights use rectangles, points use six emitting
   faces and suns use a distant panel. Spots approximate a panel without a
   cone. Unsupported graphs can fall back to socket defaults. No Cycles
   equivalence, camera shift, arbitrary procedural evaluation or hair children
   beyond those supplied by the evaluated viewport.
RT uses authored settings. A .wfl companion selects GPU Studio. OBJ/MTL and
static glTF/GLB use auto framing and a softbox, with approximate PBR/emission.
Mitsuba XML, NFF, STL, PLY and OFF use the existing converters' supported subsets.
Vulkan's standard path requires triangle/quad geometry. No silent CPU fallback.

## Verification

Windows Release on RTX 4070 Ti, DXR and Vulkan, 1920x1080, depth 4, requested
4 and 16 spp (adaptive cap for Studio). Kitchen kitchen.rt and Junkshop normal.rt with
normal.wfl rendered using the same application engine. These are previously
converted assets, not a claim of original Blender node fidelity. No scene-name
overrides. Tested native .blend import separately using a Blender 4.3 default scene and textured hair fixture.
The CPU smoke check covers a camera orbit, a material edit, progressive display,
light isolation, additive reconstruction and float EXR round trip.

## CLI

    python tools/render.py model.obj preview.png --backend dxr --size 1280 720 --spp 16
    python tools/render.py scenes/softbox_blocks.rt linear.pfm --backend cpu --build build

The CLI accepts --pipeline standard to ignore a .wfl companion. Optional
--cuda-oidn PATH_TO_DLL --albedo-guide requires Windows GPU Studio at depth 4,
CuPy, cuda.bindings, OpenCV and CUDA-capable OIDN. See [measurements](../../docs/studio-direct.md).

### Direct viewport on Windows

Select DXR or Vulkan, enable **Keep GPU session** and **GPU viewport (NVIDIA CUDA)**,
then Preview or Render Beauty. Install CuPy for your CUDA version and
`cuda-bindings` in the UI Python environment. The renderer, CUDA and the presentation device
must use the same NVIDIA GPU. Disable GPU viewport for the host path if sharing
is unavailable. Direct display is opt-in. PNG and EXR export explicitly download
the image. Guide and Light Mix captures still use the host path.
See [measurement and limitations](../../docs/ray-studio-live.md).

With GPU viewport enabled, **Async double buffer (experimental)** enables
two shared output slots and CUDA external semaphores. Requires current
Release backends on Windows. Leave off on unsupported GPUs or when it
increases latency. Extra film storage at 1080p is 31.64 MiB before alignment.
Set RAY_STUDIO_RING=1 before launch to opt in by default.

### Viewport latency and presentation

DXR or Vulkan computes the image. Both use CUDA for the handoff and display
transform. The default WGL/OpenGL presenter embedded in Tk requests swap interval
zero where available. This may allow tearing. Set RAY_STUDIO_SWAP_INTERVAL=driver
before launch to retain the driver default. Driver and compositor policy can
override the request. The async ring remains opt-in.

### Native Windows swapchains

With a current Vulkan SDK and Visual Studio, from the repository root run

    cmake -S . -B out/swap-build -DRT_STUDIO_SWAPCHAIN=ON
    cmake --build out/swap-build --config Release --target rt_studio_swapchain

Enable **Keep GPU session**, **GPU viewport (NVIDIA CUDA)** and **Native
swapchain (DXGI / Vulkan)**. Render Beauty to apply the change. DXR uses a
D3D12 direct queue and a DXGI flip-discard swapchain. Vulkan uses a Win32
surface and a Vulkan swapchain. Neither path requires an OpenGL context.
The native DLL links both APIs and needs the Vulkan runtime even for DXGI.
Set RAY_STUDIO_SWAPCHAIN_DLL to the absolute path of a trusted local build
if the DLL is elsewhere. The default path is out/swap-build/Release.

CUDA still accumulates the image and converts it into a shared BGRA8 buffer.
A GPU transfer fills the back buffer. No CPU image readback is required for
normal display. Native presentation is optional and can allow tearing.
Disable the native checkbox for the previous GL presenter. On a presentation
error the UI disables direct display and shows the frame via the CPU.

## Native compute + display (Windows)

Build the matching Release renderer and swapchain DLL with DXC on PATH.

    cmake -S . -B out/swap-build -DRT_STUDIO_SWAPCHAIN=ON
    cmake --build out/swap-build --config Release --target rt_studio_swapchain

Select DXR or Vulkan and check **Native compute + display** for Preview or
regular Beauty. This selects resident rendering and the native swapchain,
bypassing CUDA, OpenGL and the CUDA ring. CPU, Light Mix and AOV output
retain their existing paths. See [measurements](../../docs/ray-studio-live.md#native-compute-display).

### Two-slot native presentation

Rebuild both renderers and the DLL together. Native compute now alternates
between two RGBA32F input slots and keeps a separate running mean. The
worker queues up to two batches, then refills a slot only after its display
fence. To measure the same buffers with serialized scheduling, launch with
RAY_STUDIO_SERIAL_DISPLAY=1. Use 0 to force overlap. By default only
viewport-averaged batches overlap, while renderer-averaged Studio frames
remain serial. This setting has no effect on CUDA or CPU paths.
At 1920x1080 the additional plane requires about 31.64 MiB before allocation
alignment. See [the scheduling experiment](../../docs/ray-studio-live.md#two-slot-native-display).

## Paths

Production is the default for new and existing projects. Settings are saved in
.raystudio projects. Profiles never change exposure, geometry, lighting, sample
count or depth. The offline CLI shares the same policy.

    python tools/render.py scene.rt image.png --backend dxr --profile preview
    python tools/render.py scene.rt image.png --backend vulkan --profile custom --route segment

- Production preserves the original path. Reference disables the additional
  Studio indirect filter. It still uses adaptive resolve and compressed textures.
- Interactive uses shadow roulette. Preview adds diffuse suffix roulette.
  Both preserve the standard global queue or the Studio high-quality material path.
- Balanced uses a conservative [device and input policy](../../docs/studio-profiles.md).
- Custom provides one mutually exclusive route at a time. Studio (.wfl) routes
  include bounded-vndf, lens-strata, area, ears, surface-cache,
  irradiance-gradient, weight-window and fiber-shadow. Standard local routes
  split, gi, both, reservoir, hybrid, reuse, thin, tiles, residual and autogi
  change scheduling and resolve. Build these optional research shaders with
  python tools/bench_path_study.py --build-only after building both backends.

Standard studies use offline rendering. Studio budget shaders also support
resident rendering. CPU, guides and Light Mix retain the original paths.
CUDA OIDN export uses Production. The legacy --path-study flag remains an
isolated ablation that can disable material features. See the
[research inventory](../../docs/studio-inventory.md) for additional switches.

See [GPU memory experiments and calibration](../../docs/studio-memory.md)
for offline packed, sorted, packed-sorted and the three simplified Studio
pilot routes. Run python tools/tune_studio.py scene.rt --backend dxr
(or vulkan) to qualify layouts for offline Balanced on a standard scene.

Offline Custom routes `hot-bin` and `vector-bin` precompute one uint per
material for Wavefront queue classification. Both retain the original
material for shading. The second reads a group of four before selecting
the requested entry. See [measurements](../../docs/studio-memory.md).

## Offline GPU preparation

Run python tools/tune_preparation.py model.rt --backend vulkan --spp 4 --depth 4
or use dxr. Then render the same input with --profile balanced and matching
settings. Calibration is explicit because each round launches two or three
native renders. Use --memory-ratio 1 to disallow any measured local increase.
The default is 1.3 with a proportional time penalty for extra memory.
Missing or incompatible history keeps the baseline. A measured transport
layout has priority over preparation. Explicit placement, preparation or
device scheduling bypasses automatic preparation. Production is unchanged.
See [selection rules and results](../../docs/studio-memory.md#measured-offline-selection).

### GPU memory

Use Paths > GPU memory or --gpu-memory in tools/render.py. The optional
--gpu-allocations switch in tools/tune_preparation.py measures seven modes
per round plus two selective layouts on standard Vulkan scenes, replacing that input's preparation history. Balanced applies a
qualified setting only for matching inputs. Local and pool support live
sessions. BLAS packing and staging retirement are offline beauty options.
See [placement, compaction and measured tradeoffs](../../docs/studio-heap.md).

For standard Vulkan beauty, hot keeps the original raster stream on the
host and places just position, normal and UV in the local ray stream.
Ray-hot uses the same fields without the raster pass. Keep texture data
local in both modes. WFL lighting requires the existing Studio path.
See [selective residency measurements](../../docs/studio-hot.md).

For repeated static Vulkan beauty with the standard pipeline, virtual uses
GPU feedback from the previous launch to populate 1 KiB pages of the FP32
atlas. The first render can be much slower. Misses always fetch the source
texel. This setting is opt-in for reducing device memory. See
[cache behavior and results](../../docs/studio-vt.md).

### Feedback between offline jobs

Balanced observes native GPU timestamps between successive renders of the
same calibrated input. No extra frame is submitted. Two sustained slow
jobs can trigger two baseline jobs. Calibration on standard Vulkan now
tries packed host-visible vertices against a fresh control when neither
local candidate qualifies (two more launches per round). Use
--host-packed with tools/tune_preparation.py to test that pair alone.
No feedback for Production, explicit overrides or resident previews.
[Tests and limitations](../../docs/studio-memory.md#offline-timing-feedback).

## Resident display feedback

On Windows, enable Balanced, Resident, progressive rendering and native
compute display. With multiple batches Ray Studio tries the default and
alternate submission orders twice in ABBA order using ordinary draws.
The score is 75% median and 25% worst draw time. Switching requires 3%
improvement. After at least four further draws, two consecutive large
changes in GPU duration (+/-30%) or wall time (+35%) trigger new trials.
Each session and batch count has its own history. Explicit
RAY_STUDIO_SERIAL_DISPLAY=0 or 1 bypasses the controller. Production
keeps its previous policy. This is not an offline calibration.

In this mode Vulkan retains raster inputs only through continuations of
the same standard camera sequence. A fresh accumulation rebuilds them.
Native Studio Wavefront can omit rasterization completely. This depends
on the shading path, never on the identity of a scene or GPU.
See [resident measurements](../../docs/ray-studio-live.md#resident-feedback).
