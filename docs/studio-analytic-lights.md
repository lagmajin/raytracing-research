# Studio lighting and texture interpretation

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
