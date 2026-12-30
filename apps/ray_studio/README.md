# Ray Studio

Run from the repository root with Python 3, Tk, NumPy and Pillow.

    python apps/ray_studio/main.py scenes/softbox_blocks.rt
    python tools/render.py model.obj preview.png --backend dxr --size 1280 720 --spp 16
    python tools/render.py scenes/softbox_blocks.rt linear.pfm --backend cpu --build build

Build rt_render (CPU), rt_dxr (DXR) or rt_nri_vk_gbuffer_probe with its NRI shaders (Vulkan).
The GUI uses the build-hybrid-preview-dxr and build-hybrid-preview-vulkan trees, with build
as CPU fallback when the DXR Release directory is absent. The CLI accepts --build.
Open a trusted local file, choose backend, samples, depth and exposure, then Render and Save PNG.
Each render starts a fresh process. The preview is fit to window, Save copies the full resolution PNG.
PNG uses Reinhard and sRGB. PFM retains scene-linear RGB.

* RT scenes keep authored camera, size and lights. A sibling .wfl selects the GPU Studio path
  (adaptive sample cap). CPU users can explicitly ignore it with --pipeline standard in the CLI.
* OBJ/MTL and static glTF/GLB use the existing converters, bounds-based framing and a softbox.
  Model controls apply here. glTF cameras are ignored and metallic/emissive materials approximated.
* Mitsuba XML, NFF, STL, PLY and OFF use the corresponding converter's supported subset and settings.
  Check conversion warnings. Blender projects require prior export.
* Backend coverage differs. For example the Vulkan path here requires triangles or quads.
  There is no silent CPU fallback or file-name-based grading. Changing backend can change the estimator.
* Optional CLI --cuda-oidn PATH_TO_DLL --albedo-guide requires Windows GPU Studio at depth 4,
  CuPy, cuda.bindings, OpenCV and CUDA-capable OIDN. See [measurements](../../docs/studio-direct.md).
