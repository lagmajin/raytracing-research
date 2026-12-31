# Studio input transfer and transport audit

Follow [the view comparison](studio-blender-view.md) with a fresh export.
Rebuild existing .rt atlases. Byte sRGB samples must be decoded before
mixing. Float and data samples bypass the transfer. This targets Blender
4.3 default sRGB, not arbitrary custom input spaces. Atlas clipping and
resampling are unchanged. The Studio fallback uses the same conversion
but this scene used Studio and glass maps only.

Junkshop frame 1, RTX 4070 Ti 621.47, Release, 1920x1080, 12 spp,
Cycles OptiX depth 3, no denoiser, Studio depth 4 vertices, same camera
and Blender Filmic view, look, curves and exposure. Original baseline
d57f9163. Same hashes for scene.obj, native.rt, both native strand OBJs
and native.wfl. No light, exposure or scattering changes.

|Production|Mean Y / Cycles|Linear RGB MAE|RMSE|Display MAE / codes|GPU ms|
|---|---:|---:|---:|---:|---:|
|DXR old|1.9142|.063668|.125074|32.643|106.70|
|DXR decoded|.6889|.032522|.088896|19.149|102.27|
|Vulkan old|1.9139|.063657|.125024|32.641|128.63|
|Vulkan decoded|.6889|.032519|.088890|19.148|128.97|

Single draws. New CLI through PFM 4.13/4.79 s, excluding export and
display. Cycles multilayer render and write 5.84 s. Different boundaries,
no speed ranking.

## Separate light-layer capture

From repository root with bpy for reference and OpenEXR + numpy for analysis:

~~~powershell
python experiments/renderer-performance/blender_reference.py main.blend passes.exr --passes --samples 12 --depth 3
python experiments/renderer-performance/compare_studio_transport.py passes.exr layers --layer Completo --scene native.rt
~~~

Use the actual view layer name. Omit --scene to reread captures.
Previously --passes silently forced four bounces. Both comparisons use
the same three-bounce reference after fixing that override. Cycles sums
color times lighting per diffuse, glossy and transmission pass.
Studio separates sampled lights at first and later vertices. Other
includes emission and unassigned energy. Light-layer capture changes
the filtering path, so these means are not production beauty values.

|Linear Rec.709 mean|Direct|Indirect|Other|Total|
|---|---:|---:|---:|---:|
|Cycles|.045278|.005362|.000583|.051223|
|DXR old|.090340|.019682|.002043|.112066|
|DXR decoded|.038496|.003257|.001061|.042815|
|Vulkan old|.090338|.019640|.002044|.112022|
|Vulkan decoded|.038501|.003244|.001062|.042808|

## Attribution

- Every eighth row and column of one packed base image matched normalized
  PNG bytes after vertical flip within 1.83e-8 mean absolute RGB error,
  versus .210 against decoded values. A Non-Color metallic map matched
  bytes within 2.65e-8. Synthetic 0.5 input returned .214041 for byte
  sRGB and .5 for float, Linear Rec.709 and Non-Color. DXR AOV albedo Y
  fell from .34779 to .13445. Multiple reflectance factors compound.
- Three of 20 lamps have zero power. Seven points use power/(4 pi),
  ten rectangles use power/(pi area) with transformed edges. Compare
  [Cycles light setup](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/scene/light.cpp)
  and [area sampling](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/light/area.h).
  Finite-radius sampling is still approximate. No evidence for a global
  lamp multiplier.
- In path_wave.inc the Lambert response c with external 1/pi integrates
  to c. Encoded .5 is legal but reflects 2.34 times the intended .214.
  In the optical hair branch the clear TT + TRT envelope is
  (1-f)^2 tau/(1-f tau) <= 1-f for 0 <= tau <= 1 (limit at f=tau=1).
  With encounter e, pigment return c e/(1-e(1-c)) <= e, complementing
  the reduced back lobe. This is an analytic check of that branch only,
  not a furnace test of all shader variants or validation against Cycles
  hair. Both strand materials use constant pigment and .8 transmission.
  They cannot explain the changed atlas input. Remaining discrepancies
  include darker background and brighter face. Material graph coverage,
  indirect filtering and hair response still need separate isolation.
