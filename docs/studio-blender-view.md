# Blender film gate and display

For trusted local assets set RAY_STUDIO_PYTHON to a Python with bpy and
NumPy (tested with Blender 4.3.0), or use Blender on PATH. Match Blender
versions and OCIO environments. File script auto-execution is disabled.

~~~powershell
python tools/render.py model.blend frame.png --backend dxr --spp 12
python tools/render.py model.blend wide.png --backend vulkan --size 1920 1080
python tools/render.py exported.rt frame.png --backend vulkan --blend-view model.blend
~~~

Direct .blend input uses the Studio exporter, including WFL lights and
native tube conversion. For .rt input --blend-view only sets display.
No display transform is applied to PFM. The CLI and desktop host-side
Blender Beauty display use Blender Image.save_render on a float buffer
with the source scene, preserving the display device, view, look, RGB
curves, exposure and gamma. EV is an additional offset. Loading bpy and
the original project for development costs time and memory. Native GPU
swapchains, CUDA output, unrelated .rt defaults, compositor nodes and
non-Beauty data passes are outside this path. Desktop mesh import remains
separate from the CLI Studio material exporter.

The default square-pixel frame preserves physical aspect by scaling
width for non-square pixels. Explicit --size changes the gate as in
Blender, without stretching. The renderer expects horizontal FOV, obtained
from the camera frame after sensor fit. Shifted and non-perspective cameras
are rejected. Checked native resolution, vertical fit, percentage scaling,
non-square pixel aspect and shift rejection. An AgX cube exported at
160×120 on DXR and at an overridden 320×180 on Vulkan.

## Junkshop

Windows, RTX 4070 Ti, driver 621.47, Release. Original frame 1 gate
2000×1000, explicit comparison gate 1920×1080, horizontal FOV 65.296732°.
The source display is sRGB, Filmic, Medium High Contrast, EV 0, gamma 1
with curves enabled. No per-renderer fitting. World Background strength
is zero. A legacy Vulkan check missed all 17 WFL lights without an
environment and was corrected. Native geometry used 51,328 hair records.

~~~powershell
$e='experiments/renderer-performance'
$bpy=$env:RAY_STUDIO_PYTHON
New-Item -ItemType Directory -Force out/compare | Out-Null
& $bpy "$e/blender_reference.py" main.blend out/compare/cycles.exr --linear --samples 12 --depth 3
& $bpy "$e/blender_geometry.py" main.blend out/compare/ribbons.rt --studio --studio-hair --studio-glass-normal --film-size 1920 1080
python "$e/studio_tubes.py" out/compare/ribbons.rt out/compare/native.rt --native
foreach ($api in 'dxr','vulkan') {
  python tools/render.py out/compare/native.rt "out/compare/$api.pfm" --backend $api --spp 12 --depth 4 --fiber-blas oriented64 --fiber-shadow auto
}
python "$e/compare_blend_view.py" main.blend out/compare
~~~

Use a fresh directory. The comparison script requires OpenEXR 3.x
with File support, Pillow and NumPy. Cycles uses OptiX, fixed 12 spp,
three bounces, no denoising. Studio uses an adaptive ceiling of 12 spp,
four vertices, three indirect bounces and its normal indirect filter.
Different sampling, material and light approximations prevent equal-work
or equal-quality speed claims. The reference itself is noisy.

|vs Cycles|Linear RGB MAE|Linear RMSE|8-bit RGB MAE|8-bit RMSE|
|---|---:|---:|---:|---:|
|DXR|0.063668|0.125074|32.643|43.180|
|Vulkan|0.063657|0.125024|32.641|43.177|

The two Studio results differ by 0.000153 linear MAE and 0.080 display
codes. Both have about 1.91 times the Cycles mean linear Rec.709 luminance.
The legacy Reinhard preview gave a smaller DXR display MAE of 28.50
against Filmic Cycles, despite comparing different display transforms.
Matching display is necessary for attribution and does not correct
transport. The helmet became visible after replacing ribbon triangle
pairs with native axis/radius records. No scene-name override is used.

Single-run DXR/Vulkan GPU intervals 106.70/128.63 ms, render CLI to
PFM 4.85/5.96 s excluding Blender export and development. Cycles reported
8.76 s for render and EXR write. These intervals have different boundaries.
The application display function was byte-checked against all three PNGs.
