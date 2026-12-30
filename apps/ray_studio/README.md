# Ray Studio

Run from the repository root with Python 3 and Tk. Build rt_render (CPU), rt_dxr
(DXR) or rt_nri_vk_gbuffer_probe and its NRI shaders (Vulkan) first.

    python -m pip install numpy Pillow OpenEXR opencv-python
    python apps/ray_studio/main.py scenes/softbox_blocks.rt
    python apps/ray_studio/check.py

The GUI uses build-hybrid-preview-dxr and build-hybrid-preview-vulkan, with build
as CPU fallback if the DXR Release directory is absent. Use trusted local assets.
The RT directory must be writable for temporary scene copies and backend caches.

1. Open a file and click Preview. Drag to orbit, right-drag to pan and scroll to dolly.
   During interaction a sampled point cloud represents supported shapes. Release to
   render at up to 480 pixels on the long axis. Reset view restores the source camera.
2. Render uses the scene resolution. Progressive preview shows 1, 4, 16 ... samples
   up to the requested cap. CPU averages new batches by sample count. GPU, guide
   and Light Mix jobs rerender at increasing caps, so leave this off for throughput.
3. Surface lists top-level materials after Preview. Edit the RT definition, Apply
   and render. Existing maps stay bound. This edits parameters, not node graphs.
4. Edit emissive material RGB or a numbered Studio light. Browse replaces the
   environment with a linear HDR/EXR/PFM on supported paths. The backend may
   reject unsupported inputs. OBJ and glTF also expose softbox and framing controls.
5. Light Mix isolates one source per full render. Select it before Render, then
   edit RGB gain and click Update image without retracing. Light = 2*(full-half),
   Rest = full-Light in linear RGB. Sampling changes can add noise or negative
   residuals. This is a paired estimate, not a native single-pass decomposition.
   Save PNG exports the current view (Reinhard/sRGB). Save EXR exports linear
   mixed Beauty and available original Light, Rest and CPU albedo/normal layers.
6. Save project writes a .raystudio JSON file with absolute asset references,
   overrides, camera offsets, mix and render settings. Open it to restore. Keep
   the source assets in place. Pixel data and generated caches are not embedded.
7. Open a .blend with Blender on PATH or set RAY_STUDIO_PYTHON to a Python
   interpreter with bpy 4.3 (local out/bevel-env is also detected). Auto-execution
   is disabled. Imports the active perspective camera, evaluated viewport meshes,
   constant material parameters, world color and rectangular light approximations
   including downward-facing local quads for points. Linked textures, complex
   nodes, hair, sun/spot lights, camera shift and Cycles parity are outside this subset.

RT uses authored settings. A .wfl companion selects GPU Studio. OBJ/MTL and
static glTF/GLB use auto framing and a softbox, with approximate PBR/emission.
Mitsuba XML, NFF, STL, PLY and OFF use the existing converters' supported subsets.
Vulkan's standard path requires triangle/quad geometry. No silent CPU fallback.

## Verification

Windows Release on RTX 4070 Ti, DXR and Vulkan, 1920x1080, depth 4, requested
4 spp (adaptive cap for Studio). Kitchen kitchen.rt and Junkshop normal.rt with
normal.wfl rendered using the same application engine. These are previously
converted assets, not a claim of original Blender node fidelity. No scene-name
overrides. Tested native .blend import separately using a Blender 4.3 default scene.
The CPU smoke check covers a camera orbit, a material edit, progressive display,
light isolation, additive reconstruction and float EXR round trip.

## CLI

    python tools/render.py model.obj preview.png --backend dxr --size 1280 720 --spp 16
    python tools/render.py scenes/softbox_blocks.rt linear.pfm --backend cpu --build build

The CLI accepts --pipeline standard to ignore a .wfl companion. Optional
--cuda-oidn PATH_TO_DLL --albedo-guide requires Windows GPU Studio at depth 4,
CuPy, cuda.bindings, OpenCV and CUDA-capable OIDN. See [measurements](../../docs/studio-direct.md).
