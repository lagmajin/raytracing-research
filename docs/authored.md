# Full HD material and lighting comparisons

The table below records the original experiment. See the [latest startup comparison](startup.md) for the new preset and fresh Cycles and Mitsuba measurements. The custom PFM files matched this original run byte for byte.

This measures conversion fidelity. See also the [controlled direct-light test](parity.md), [raw measurements](authored-results.json) and [artwork credits and terms](gallery/README.md).

Each grid contains four 1920 × 1080 renders. **Top left** is this project. **Top right** is the native renderer at 16 spp. **Bottom left** is the other renderer using a conversion. **Bottom right** is the native 128 spp reference. The previews multiply linear RGB by 0.25 for Kitchen and 1 elsewhere, then apply sRGB and JPEG compression. Scores use the original linear buffers.

| Scene | Path | Median seconds | Linear RGB RMSE ↓ | Block SSIM ↑ |
|---|---|---:|---:|---:|
| Junkshop | Vulkan Studio | 5.9750 | 0.108330 | 0.553048 |
| | Cycles native | 5.3028 | 0.050415 | 0.753605 |
| | Mitsuba conversion | 1.5359 | 0.233735 | 0.305529 |
| Classroom | Vulkan room | 7.0450 | 0.229303 | 0.381346 |
| | Cycles native | 2.1826 | 0.101145 | 0.532896 |
| | Mitsuba conversion | 1.3563 | 1.048082 | 0.104877 |
| Kitchen | DXR | 2.5939 | 0.778127 | 0.236106 |
| | Mitsuba native | 1.0181 | 0.225623 | 0.354882 |
| | Cycles conversion | 2.5454 | 0.726249 | 0.267645 |

## Junkshop

![Junkshop full HD comparison](gallery/junkshop-authored.jpg)

The Blender scene is the reference. Vulkan uses the Studio atlas, 17 extracted sources, strand proxies, glass maps and lens settings. The dial-specific correction is off. The face and ground remain too bright. Mitsuba uses baked base color and emission, averaged metallic and roughness, thin lens and simplified strand shading. Hiding directly visible emitters removes a large camera-visible sampling panel but also loses luminous details on the sign and bulbs.

## Classroom

![Classroom full HD comparison](gallery/classroom-authored.jpg)

The old gallery image used the geometry-only export with proxy lights. A point-fixture export stores seven radial sources, hidden sampling rectangles and visible lamp shades. The Vulkan launcher now selects the day shader for that metadata when no alternative shader is requested. The gallery uses a separate 128-frame render. A regression check measures 16 × 16 center patches at the four visible ceiling lights. Vulkan gives 1.886–1.892 versus Cycles 1.957 in linear RGB. This detects dark lamps at this camera. It cannot establish a match in shape, light distribution or indirect transport.

The Vulkan export includes procedural nodes, sun, sky and openings. Differences remain around the windows and chalkboard. The Mitsuba port approximates coat, glass and glow, substitutes ideal points for finite emitters and lacks the room shader's sky portals. Its HDR peak exceeds 1000 versus 3.53 in the reference. This conversion failed to reproduce the source.

## Country Kitchen

![Kitchen full HD comparison](gallery/kitchen-authored.jpg)

The original Mitsuba XML supplies the reference. DXR and Cycles share the existing material conversion, four emissive rectangles and OBJ geometry. Cycles rebuilds flat triangles and UVs. Plastic, masks, bump, conductors and thin glass are simplified. The window and tabletop differ substantially from the original.

## Measurement boundaries

Windows, RTX 4070 Ti, driver 621.47, Blender 5.0.1 OptiX, Mitsuba 3.9.1 CUDA RGB, Release GPU binaries. Each listed time is the median of three fresh processes including startup, loading prepared files, rendering and writing output. Offline conversion and scoring are excluded. Native and custom runs use alternating order after the reference. Secondary ports were timed separately. OS and driver caches were not reset. Compilation, output formats and scene sizes differ. Classroom also saves a PNG. Custom GPU workload medians were 368.49 ms, 144.61 ms and 117.52 ms in table order. They cannot be compared with process times.

Native engines and secondary ports use 16 spp and seed 42. References use 128 spp and seed 113. Depth is four bounces in Blender and depth five in Mitsuba and DXR. Vulkan Classroom averages 16 frames with two area samples, Studio uses an adaptive 16-sample cap with internal filtering. No external denoising. Budget and estimator differences preclude equal-quality speed claims.

Metrics use the last saved frame, including outliers. SSIM uses non-overlapping 8 × 8 linear luminance blocks with population moments and fixed stabilizers 0.01² and 0.03². Compare within a scene. The reference is noisy and shares code with one contestant.

## Reproduce

Use trusted local assets and the [Studio](studio-baseline.md), [Vulkan Classroom](classroom-lobes.md) and DXR Release builds, including roomday.spv and resolve.spv. Extract the [Blender benchmark files](https://opendata.blender.org/benchmarks/metadata/) to the locations below. Use Python with NumPy and Pillow, a bpy export environment and a CUDA Mitsuba environment.

~~~powershell
$env:BLENDER = 'C:\path\to\blender.exe'
$env:MITSUBA_PY = '.venv\Scripts\python.exe'
$bpy = 'C:\path\to\bpy-env\Scripts\python.exe'
python tools/interior_pair.py
& $bpy experiments/renderer-performance/blender_geometry.py out/classroom/main.blend out/classroom/fixture.rt --classroom-fixtures
& $bpy experiments/renderer-performance/blender_geometry.py out/junk-data/junkshop/main.blend out/interiors/studio/fiber.rt --studio --studio-hair --studio-glass-normal
python experiments/renderer-performance/studio_tubes.py out/interiors/studio/fiber.rt out/interiors/studio/normal.rt --native
python experiments/parity/authored.py
python experiments/parity/pack_authored.py
python experiments/parity/time_ports.py
& $env:MITSUBA_PY experiments/parity/score_authored.py
~~~

The offline packer expects these specific exports, including sequential Blender face vertices and untransformed Kitchen OBJ files. Outputs under out/authored are replaced on rerun. To check the fixtures after export:

~~~powershell
python experiments/renderer-performance/classroom_vk.py out/classroom/fixture.rt out/classroom/preview.png --standard --frames 128 --timing-batches 1
~~~
