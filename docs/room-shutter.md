# Moving window casters and textured interiors

Windows Release, RTX 4070 Ti. [Raw GPU timestamps, image hashes and differences](measurements/room-shutter.json). Camera and base geometry fixed. No history or denoising. Both rooms use 3840×2160 centered rays, 2×2 box reconstruction to 1920×1080. This is offline full ray tracing. The former interactive 1 spp measurements do not apply.

## Shadow-only experiment

The original rooms are static. The optional shader fixtures add two deforming opaque shadow-only triangles in a fixed plane in front of the window. Each exposure averages 32 midpoint times. Static visibility still uses hardware RT. Apply the extra attenuation to direct light and non-camera emitter hits only. This is a restricted visibility integral, not general animated mesh rendering. No triangle represents a transparent material. Window selection and axes are room-specific.

* 77 and 80, partial. Two contiguous time pieces may be covered by different triangles. A failed sufficient test falls back to the same 16 midpoint tests for that piece. No polynomial root isolation or Sturm solver on the GPU. Gaps between quadrature times can be missed by quadrature in both versions.
* 78 and 79, partial. Each depth and oriented edge test is a determinant with three affine columns. Its four cubic Bernstein coefficients, with positive binomial factors omitted, must be strictly of one sign after winding normalization. The GPU function accepts five linearly moving points. In these renders only triangle vertices move. No SOS extension or moving camera/endpoint validation.
* Fixed plane specialization. The piercing point is constant, each signed edge area is quadratic. For f on [0,1] test f(0), 2f(1/2)−(f(0)+f(1))/2, f(1). Three positive edges imply full occlusion, one strictly negative edge excludes that face. The fixture keeps winding and stays within one unit of its center. An early prototype assumed positive X for Bathroom, reversing its winding and missing the shutter. The normal now comes from the oriented basis and the test requires a nonzero shutter effect.
* These implications hold in real arithmetic. Shader margins are empirical, not directed rounding. The finite precision comparison is against identical shutter quadrature, not continuous ground truth.

GPU time in ms per 4 spp image, depth 3. Seven resident dispatches per variant, one batch, desktop load uncontrolled. DXR uses the resident timestamp series, Vulkan uses the batch timestamp divided by seven. Scene setup, downsampling and presentation excluded. Wall seconds in JSON include process launch through output for the run. No universal speed claim.

| Room/API | Without shutter | 32 tests | Cubic | Fixed plane | Fixed vs 32 |
|---|---:|---:|---:|---:|---:|
| Kitchen DXR |26.94|42.61|65.76|40.14|1.06×|
| Bathroom DXR |15.61|20.92|38.07|23.13|0.90×|
| Kitchen Vulkan |11.55|25.79|23.62|15.05|1.71×|
| Bathroom Vulkan |8.70|14.53|16.18|11.95|1.22×|

For both variants the native HDR hash matches the brute path in three combinations. Kitchen Vulkan differs at one output pixel, peak absolute channel error 0.00087548, RGB MSE 2.62e-13. The reason is unresolved. Neither variant is a default. The masks skip analytic shadow tests, not main-scene BVH rays. GPU timings include unrelated shading.

## Material control

The native preset uses room albedo maps, authored OBJ normals, mirrors, dielectrics, GGX conductors and maps plastic/roughplastic to a dielectric coat over diffuse with the XML roughness floored at 0.125. Vulkan evaluates the coat with cosine sampling. It now orients two-sided shading normals even without a sky and rejects invalid hemispheres. Before this correction the Bathroom Vulkan 4 spp image had mean 4.907 and peak 5779.2. Afterward mean 2.952 and peak 403.7. Highlights still vary between samplers.

The separate Mitsuba 3.10 CUDA reference uses the original XML with original materials and tent filter, depth 17, eight 4 spp batches. Native 32 spp uses depth 6 and eight transport samples at each of four fixed subpixels. DXR uses one resident dispatch, Vulkan accumulates eight frames. The reference differs in sampling, depth, MIS and reconstruction. Native texture resolution, mask opacity, bump maps, thin glass, conductor Fresnel, roughness floor and nonlinear plastic are not fully matched. For the short-depth comparison use the original material 4 spp box-filtered image from matched_rooms.py.

| Room/API | Native 32 spp GPU ms | Display RMSE vs original XML 32 spp |
|---|---:|---:|
| Kitchen DXR |242.48|0.1168|
| Kitchen Vulkan |267.48|0.0933|
| Bathroom DXR |287.65|0.1422|
| Bathroom Vulkan |265.93|0.1445|

Display error uses 8-bit Reinhard + sRGB normalized to [0,1]. No equivalence claim. In the 4 spp comparison against the deeper XML reference, Kitchen DXR RMSE falls only from 0.3358 to 0.3343. Noise remains.

## Reproduction

Prepare interiors and the matched gallery as in [lean GI](lean-gi.md). Build rt_room_dxr and rt_dxr in build-hybrid-preview-dxr, rt_projected_vk and rt_nri_vk_gbuffer_probe in build-hybrid-preview-vulkan. Use UTF-8 redirection. Select --roomhq, --castref, --castcert or --castplane for DXR and corresponding cuts/*.spv for Vulkan. See scripts for full arguments. The report expects both APIs and the matched files, and rejects a missing shutter effect or peak absolute HDR difference above 0.001.

```powershell
$d = 'experiments/renderer-performance'
python "$d/room_shutter.py" > out/resrun.log
python "$d/room_shutter.py" --quality > out/high32.log
python "$d/room_report.py"
```

Outputs under out/transport/shutter. The OBJ reader now skips zero initialization of its 256 KiB scratch and bypasses identity position transforms while retaining normal renormalization. Both room runners enable asynchronous texture setup. These setup changes were not timed in isolation. Full-ray Vulkan still allocates raster resources, a future memory optimization.
