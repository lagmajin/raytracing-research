# NRI Vulkan offscreen G-buffer probe

`rt_nri_vk_gbuffer_probe` is a standalone Vulkan raster pass meant to validate the first screen-space visibility buffer needed by a hybrid renderer. It loads a `.rt` scene through `rtcore`, creates an offscreen Vulkan render pass, wraps its native Vulkan device with NRI v192, and compares the returned attachment data against `Scene::intersect` at the same pixel centers.

The color attachments are world position (RGBA32F), oriented geometric normal (RGBA32F), camera-to-hit distance (R32F), scene material index (R32_UINT), scene primitive index (R32_UINT), interpolated shading normal (RGBA32F), and raw UV (RGBA32F). A D32F depth attachment resolves nearest visible surface. Miss IDs are `0xffffffff`; raster-edge pixels use that same ID sentinel and position alpha 2 so a hybrid consumer can tell them from cleared misses (position alpha 0). Interior hit position alpha is 1. Quads are split into two raster triangles but preserve their single scene primitive index.

The framebuffer origin and readback rows are top-left / top-down. The vertex shader projects the scene's `CameraFrame` and flips Vulkan NDC Y so raster pixel `(x,y)` uses the same center `(x+0.5,y+0.5)` as `cameraRay`. Vulkan divides clip coordinates by `w`, so the shader scales NDC x/y by camera depth before writing `gl_Position`; writing normalized x/y directly with camera depth as `w` would shrink geometry by another depth factor. Ray distance is `length(position-eye)`, matching the CPU unit-ray `Hit.t` within float conversion tolerance. Pixel-center edge coverage can differ between ray intersection and Vulkan's top-left fill rule; the shader tags an edge band for exact-ray fallback rather than treating that raster decision as final.

The CPU reference intersects in double precision while vertex positions, clip coordinates, and raster interpolation use 32-bit floats. The default `interpolate` mode preserves the raster-interpolated world position. It allows maximum absolute world-position component and ray-distance errors of `5e-4`. On an RTX 4070 Ti, the 64x64 triangles scene had maxima `2.54404e-4` and `2.73503e-4`; 999 pixels exceeded `3e-5` in position, 746 in distance, and 1003 in either metric. An 80x48 variant had maxima `2.38721e-4` and `2.40187e-4`, with 1722 exceeding `3e-5` in either metric. A low-resolution 8x8 version kept IDs and coverage but had 12 pixels beyond `5e-4` (max position and distance errors `0.00329` and `0.00343`).

`--position-mode ray-plane` recomputes the pixel-center camera ray from `gl_FragCoord` and intersects the selected flat primitive plane. The 64x64 test then had zero pixels beyond `3e-5`, with maximum position and distance errors `9.66e-7` and `1.00e-6`; the 80x48 test also had zero, with maxima `8.22e-7` and `1.01e-6`. The 8x8 downscale had zero beyond `3e-5`, with maxima `5.41e-7` and `5.13e-7`. The selected plane's CPU ray intersection differed from the full CPU hit by at most `4.44e-16` in these scenes. This is a correctness comparison, not a timing result; the mode adds per-fragment ray construction and a plane solve.

The ray-plane mode tags edge pixels with position alpha 2 and plane-solve fallback pixels with alpha 3; both receive miss-sentinel IDs so a hybrid consumer can resolve them with its exact ray path. It falls back when the plane normal is degenerate, the absolute ray/normal dot product is below `0.1`, or the intersection is non-finite or behind the camera. A 64x64 grazing-plane fixture routed 126 pixels to this fallback. A separate 8x8 shared-edge fixture routed 4 pixels to the edge fallback, counted separately from misses. IDs are required to match exactly outside either fallback category. For stable pixels, the fragment shader evaluates authored shading normals and UV from the analytically reconstructed hit position and each primitive's affine attribute basis. This avoids making attribute values depend on raster interpolation roundoff. In the 64x64 OBJ fixture, GPU/CPU maximum errors were `1.23e-7` for shading normal and `2.78e-7` for UV, with zero values over `3e-5`; other world scales and angular configurations still need validation.

## One-command hybrid preview

Use the shared preview front end to build the selected backend, render a linear PFM, and convert it with the existing `tools/preview.py` display path:

```powershell
python tools/hybrid_preview.py scenes/triangles.rt --backend vulkan --output out/triangles-preview.png
```

CPU, Vulkan, and DXR use the same front end:

```powershell
python tools/hybrid_preview.py tests/data/hybrid_attribute_multilight.rt --backend cpu --output out/cpu-preview.png
python tools/hybrid_preview.py tests/data/hybrid_attribute_multilight.rt --backend vulkan --output out/vulkan-preview.png
python tools/hybrid_preview.py tests/data/hybrid_attribute_multilight.rt --backend dxr --output out/dxr-preview.png
```

Each backend gets a separate CMake directory by default (`build-hybrid-preview-cpu`, `build-hybrid-preview-vulkan`, `build-hybrid-preview-dxr`). CMake configure runs only when that directory is new or has incompatible backend options; each call still runs the incremental target build to pick up source changes. CPU config disables optional DXR/NRI dependencies. Vulkan enables NRI/Vulkan with NRI D3D12 off. DXR enables the D3D12 hybrid target with NRI off. DXR requires the Windows DXR toolchain; Vulkan requires NRI v192 and the Vulkan SDK; CPU needs only the normal project build dependencies. `--build-dir` can select an existing backend-specific build directory.

The Vulkan adapter builds current SPIR-V dependencies and runs hybrid direct lighting with `--shadow-segment offset-origin --no-visibility`. The DXR adapter uses the matching no-visibility hybrid command; the CPU adapter runs the same deterministic direct-attribute reference. Manual shader paths and visibility TSVs are hidden from this user path. The preview converter defaults to Reinhard tone mapping and sRGB PNG output; `--exposure`, `--exposure-ev`, `--auto-exposure`, and `--tone-map` configure display conversion. Add `--pfm-output out/triangles-linear.pfm` to keep the linear render. Backend adapters own build and render arguments; the shared front end owns PFM-to-PNG conversion.

Current hybrid-preview scope is opaque triangle/quad direct lighting, authored vertex normals, and linear albedo maps with material UV transforms and repeat/bilinear LOD0. Unsupported geometry or features produce the backend's explicit diagnostic and do not create a PNG. Configure/build failures name the CMake step and retain its output. `tests/hybrid_preview_cli.py --build-dir build-hybrid-preview-vulkan` exercises the convenience command, image conversion, retained PFM, and normal-map rejection. `tests/hybrid_preview_backends_cli.py` compares CPU, Vulkan, and DXR PFM/PNG output and checks that unsupported-feature errors reach the caller.

## Build and run

The target is opt-in under `RT_ENABLE_NRI_PROBE` and requires NRI v192 plus the Vulkan SDK. If only the Vulkan probes are needed, set `RT_NRI_ENABLE_D3D12=OFF`; this avoids building NRI's optional D3D12 backend. When `glslangValidator` is found, CMake compiles and tracks the current shader sources under `build-nri-probe/nri-shaders`; use those generated files:

```powershell
cmake -S . -B build-nri-probe -DRT_ENABLE_NRI_PROBE=ON -DRT_NRI_ENABLE_D3D12=OFF
cmake --build build-nri-probe --config Release --target rt_nri_vk_gbuffer_probe
build-nri-probe/rt_nri_vk_gbuffer_probe.exe scenes/triangles.rt build-nri-probe/nri-shaders/nri_gbuffer.vert.spv build-nri-probe/nri-shaders/nri_gbuffer.frag.spv
build-nri-probe/rt_nri_vk_gbuffer_probe.exe scenes/triangles.rt build-nri-probe/nri-shaders/nri_gbuffer.vert.spv build-nri-probe/nri-shaders/nri_gbuffer.frag.spv --position-mode ray-plane --dump-tsv build-nri-probe/gbuffer.tsv
python tests/nri_vk_gbuffer_attributes.py --cpu out/cpu-hybrid-src-id/rt_hybrid_primary.exe --gpu build-nri-probe/rt_nri_vk_gbuffer_probe.exe --vert build-nri-probe/nri-shaders/nri_gbuffer.vert.spv --frag build-nri-probe/nri-shaders/nri_gbuffer.frag.spv
```

The G-buffer scene subset is triangles and quads with a pinhole camera. It supports authored OBJ vertex normals and raw UVs; spheres, aperture, and media are rejected. `--dump-tsv` writes `RT_GBUFFER_REFERENCE 3` with top-down pixel-center records, scene primitive/material IDs, geometric and shading normals, raw UVs, and explicit edge/plane fallback flags at float `max_digits10` precision. The probe reports CPU/GPU hit counts, fallbacks, ID mismatches, strict `3e-5` exceedance counts, and maximum position/normal/UV/distance errors. This is an offscreen correctness test, not a beauty renderer or a performance benchmark.

## Optional direct-light shadow pass

`--direct-shadow` opts into Vulkan `VK_KHR_acceleration_structure` and `VK_KHR_ray_query`. It requires `--position-mode ray-plane`, at least one triangle or quad area light, and diffuse/light/unlit materials. Authored OBJ vertex normals and opaque albedo maps are supported. Material UV scale/offset is applied to raw interpolated UVs, followed by repeat-wrapped bilinear LOD0 sampling from linear PFM values. Quad lights use the Type C profile for area samples and camera or indirect hits. Rebuild the probe and SPIR-V together. Normal maps, opacity maps, spheres, aperture, and media are rejected with diagnostics; the prototype does not silently approximate their shading or visibility. It builds a BLAS and TLAS from the same triangle list, then dispatches one compute invocation per pixel. Position alpha 2 (raster edge) and alpha 3 (failed plane solve) trigger a camera-ray query to recover the primary surface before shading. For each eligible area light, the pass takes one fixed sample at `(0.5,0.5)` and sums the direct diffuse contribution. It emits linear float32 PFM plus a top-down visibility TSV with one `(x,y,light_primitive_id)` row per eligible shadow ray. Rows where either light or surface cosine is zero are omitted, matching the CPU direct-reference output domain. PFM rows follow the renderer's bottom-up payload convention.

On the shared 64x64 attribute fixture with an imported smooth-normal triangle, a 4x4 linear albedo PFM, nonidentity UV transform, blocker, and two area lights, the Vulkan hybrid and full-primary-ray routes each matched all 1328 CPU visibility rows, including blocker/source IDs. Maximum blocker-distance error was `5.47e-6`; CPU/GPU PFM maximum absolute difference was `1.08e-6` for hybrid and `1.20e-6` for full-ray. A flat-material two-light control retained exact row parity and a `1.32e-6` PFM maximum difference from the legacy CPU direct output. A repeat test with negative and greater-than-one transformed UVs had a `1.55e-6` PFM maximum difference; a constant `(0,0)` UV case exercised the bilinear wrap seam and had `7.16e-7`. These are correctness checks for LOD0 and the stated material subset, not performance measurements or validation of mip selection.

The default `--shadow-segment original` keeps the prior segment contract: `wi=normalize(lightPoint-position)`, origin `position+normal*1e-7`, `tMin=1e-7`, and `tMax=distance(position,lightPoint)-2e-7`. `--shadow-segment offset-origin` recomputes the direction and distance from the offset origin, then uses `tMax=distance(origin,lightPoint)-2e-7`; diffuse cosines and inverse-square falloff still use the original receiver-to-light vector. Both retain narrow candidate filters: a hit is ignored only when it has the receiver's scene primitive ID and lies within `1e-5` of the origin, or when it is the sampled light primitive within `max(1e-5, segmentDistance*1e-6)` of the sampled endpoint. Other primitive IDs remain blockers even at small positive `t`. The visibility TSV adds `blocker_primitive_id`, `blocker_t`, and `source_primitive_id` so these decisions can be inspected.

The RTX 4070 Ti Vulkan 1.4 run of `scenes/triangles.rt` produced 2252 shadow samples and matched the CPU visibility mask at every pixel. Linear PFM maximum absolute difference was `1.13e-6` and mean absolute difference `2.39e-8`. Before candidate filtering, 121 visibility differences split into 77 same-primitive hits with `t<1e-5` and 44 sampled-light endpoint hits. A dedicated 1x1 test in `tests/data/nri_close_distinct_blocker.rt` places a different-primitive blocker at `t=4.39182e-6`; both CPU and GPU report it blocked, with identical PFM output.

The layered shared fixture from `tools/generate_hybrid_primary_fixture.py` exposed two CPU-reference endpoint hits at 64x64, `(0,63)` and `(63,63)`. The primary surface is primitive 63 and both points lie on its quad's internal diagonal. The old CPU shadow segment also intersects sampled light primitive 65 at `t=3.6167340248769939`, just `9.3e-10` before its `tMax`; this is the sampled endpoint, not a blocker. Both Vulkan segment modes and the D3D12 probe report these pixels visible. Moving the separate blocker quad by `1e-4` in x or y leaves the case unchanged. The CPU production direct-light path already aims from the offset origin; the older `rt_hybrid_primary --dump-direct` comparison path used the original direction and is retained as a diagnostic control. The `offset-origin` GPU mode makes this segment choice explicit while preserving `original` for historical comparisons.

The multi-light fixture `tests/data/nri_two_area_lights.rt` has light primitive IDs 4 and 5. With `--shadow-segment offset-origin`, CPU/GPU emitted 852 per-light visibility rows, matched every row, and produced a PFM with maximum absolute difference `1.31e-6` and mean `3.37e-8`. With the old segment, the CPU control marked five rows for light 5 blocked by its sampled endpoint; Vulkan's endpoint filter leaves them visible. This is the same endpoint issue seen in the layered fixture, while distinct blockers remain blocked.

The visibility SSBO reserves 16 bytes per pixel/light pair. The probe rejects a table larger than the smaller of the device's `maxStorageBufferRange` and an explicit 128 MiB cap, reporting required and allowed sizes before building the AS. A 1024x1024 scene with nine area lights requests 144 MiB and is rejected; a scene with no area lights is rejected with a separate diagnostic. Multi-light work and visibility storage both grow with `width * height * light_count`; this fixed-sample loop is an exact sum for the supported subset, not a scalable light-selection strategy for scenes with many emitters.

When only the image is needed, pass `--no-visibility` after the PFM path. This uses a 16-byte dummy descriptor because the compute pipeline keeps a fixed binding layout, but does not allocate, write, barrier, or read back the pixel-by-light visibility table and does not create a TSV. Image accumulation and light evaluation are unchanged. The multi-light check compares this mode against the CPU PFM; its maximum absolute difference was `1.31e-6`. The TSV mode remains the diagnostic default when a TSV path is supplied.

## Triangle position storage and position fetch experiment

The original probe stores scene/material IDs, a normal, three positions, and three edge-neighbor indices per triangle in a 96-byte metadata record. The raster vertex buffer already contains the same three triangle positions as an unindexed stream of 56-byte vertices. `--triangle-positions vertex-buffer` uses a compact 48-byte metadata record and reads positions from that existing vertex buffer instead. This removes 48 bytes of duplicated triangle metadata per triangle, or half of that metadata allocation, while retaining the source vertex buffer. It requires compiling the compute shader with `-DNRI_COMPACT_TRIANGLE_DATA=1`.

`VK_KHR_ray_tracing_position_fetch` can retrieve the vertices of a ray-query candidate from the acceleration structure. It cannot provide raster G-buffer positions before a ray-query hit exists. The experimental `--position-fetch` path uses the extension for the selected primary ray-query candidate and the source vertex buffer for edge-neighbor checks. It also requires the compact shader macro plus `-DNRI_POSITION_FETCH=1`, device feature negotiation, and `VK_BUILD_ACCELERATION_STRUCTURE_ALLOW_DATA_ACCESS_BIT_KHR`. Current probe instances use the identity transform; position-fetch values are object-space positions, so transformed instances need an explicit object-to-world conversion before this mode can support them.

On an RTX 4070 Ti, the 132-triangle 512x384 fixture used 12,672 bytes of metadata in the original path and 6,336 bytes in either compact path. The existing source vertex buffer was 22,176 bytes, and the AS storage allocation was 13,312 bytes in both compact paths. Therefore position-fetch did not reduce storage compared with sharing the existing buffer; it adds the extension and data-access AS build flag. CPU/GPU output remained exact for the two-light, shared-edge, near-parallel, and close-distinct-blocker fixtures: visibility TSVs and PFM outputs from position-fetch matched the shared-buffer mode byte-for-byte. CPU PFM maximum differences were `1.31e-6` for the two-light fixture and `5.96e-8` for the shared-edge fixture.

For a same-process source comparison, `--position-fetch-benchmark` builds one data-access AS and runs full-primary-ray dispatches using the shared vertex buffer and position-fetch path in alternating AB/BA order. It reuses the same compute pipeline and AS, performs 32 dispatch repeats between each GPU timestamp pair, and writes the two outputs after timing. One RTX run on the 132-triangle 512x384 fixture had shared-buffer median `1.383 ms` per 32-repeat batch and position-fetch median `1.404 ms`; the paired ratio median was 1.0145. Six of seven pairs ranged from 1.53% faster to 6.55% slower for position-fetch, while the last fetch sample was a 2.18 ms outlier. This does not show a reliable speed benefit. The buffer path is the default compact-storage choice; position-fetch remains an opt-in comparison.

The nine-emitter endpoint fixture uses 3834 eligible pixel/light rows. With `--shadow-segment offset-origin`, both compact position sources matched the CPU visibility mask and PFM (maximum absolute difference `1.37e-6`). With the historical `original` segment, CPU/GPU visibility differed on 268 rows: 260 CPU rows hit their own sampled-emitter endpoint, and eight other rows were CPU-visible while Vulkan saw emitter primitive 4 as an occluder. The PFM maximum difference was `0.04694`; the position-buffer and position-fetch outputs were still byte-identical. This is a shadow-segment endpoint issue, not a position-source difference.

Compile the optional variants separately:

```powershell
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -DNRI_COMPACT_TRIANGLE_DATA=1 -S comp shaders/nri_hybrid_direct_shadow.comp -o build-nri-probe/Release/nri_hybrid_direct_shadow.compact.spv
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -DNRI_COMPACT_TRIANGLE_DATA=1 -DNRI_POSITION_FETCH=1 -S comp shaders/nri_hybrid_direct_shadow.comp -o build-nri-probe/Release/nri_hybrid_direct_shadow.position-fetch.spv
build-nri-probe/Release/rt_nri_vk_gbuffer_probe.exe tests/data/nri_two_area_lights.rt build-nri-probe/Release/nri_gbuffer.vert.spv build-nri-probe/Release/nri_gbuffer.frag.spv --position-mode ray-plane --direct-shadow build-nri-probe/Release/nri_hybrid_direct_shadow.compact.spv buffer.pfm buffer.tsv --triangle-positions vertex-buffer --shadow-segment offset-origin
build-nri-probe/Release/rt_nri_vk_gbuffer_probe.exe tests/data/nri_two_area_lights.rt build-nri-probe/Release/nri_gbuffer.vert.spv build-nri-probe/Release/nri_gbuffer.frag.spv --position-mode ray-plane --direct-shadow build-nri-probe/Release/nri_hybrid_direct_shadow.position-fetch.spv ignored.pfm ignored.tsv --position-fetch-benchmark 7 buffer.pfm buffer.tsv fetch.pfm fetch.tsv --shadow-segment offset-origin --benchmark-repeats 32
```

`tests/data/nri_shared_edge_direct.rt` exercises the primary edge fallback. Four pixels use RT fallback. At those pixels, float traversal can report only one side of a shared edge even when the CPU's double-precision intersection accepts the other side. During CPU upload, each triangle edge is keyed by its sorted, bitwise float endpoint coordinates and linked to the triangle across that exact edge. The GPU fallback checks only those recorded neighbors, with a `2e-6` barycentric edge band and a 4-ULP distance tie. It does not promote a distinct, nearby parallel surface because that surface has different edge endpoint keys. Reversing the two triangle declarations in `tests/data/nri_shared_edge_direct_reversed.rt` preserves CPU/GPU agreement even though primitive IDs and material colors swap. The `tests/data/nri_near_parallel_surfaces.rt` fixture puts a second surface `5e-7` behind the first; the nearer surface remains selected, rather than being replaced because its ID is lower. The shared-edge fixtures each use four RT fallback pixels, all 16 visibility rows match, and the PFM maximum absolute difference is `5.96e-8`. The near-parallel fixture's PFM maximum absolute difference is `1.49e-8`.

The target's CMake dependencies regenerate the current SPIR-V files when their shader sources change. Replace the CPU executable path with the local `rt_hybrid_primary` build if comparing against a CPU reference.

```powershell
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -S vert shaders/nri_gbuffer.vert -o build-nri-probe/Release/nri_gbuffer.vert.spv
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -S frag shaders/nri_gbuffer.frag -o build-nri-probe/Release/nri_gbuffer.frag.spv
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -S comp shaders/nri_hybrid_direct_shadow.comp -o build-nri-probe/Release/nri_hybrid_direct_shadow.comp.spv
build-nri-probe/Release/rt_nri_vk_gbuffer_probe.exe tests/data/nri_close_distinct_blocker.rt build-nri-probe/Release/nri_gbuffer.vert.spv build-nri-probe/Release/nri_gbuffer.frag.spv --position-mode ray-plane --direct-shadow build-nri-probe/Release/nri_hybrid_direct_shadow.comp.spv build-nri-probe/Release/close-gpu.pfm build-nri-probe/Release/close-gpu.tsv
build-nri-probe/Release/rt_nri_vk_gbuffer_probe.exe tests/data/nri_shared_edge_direct.rt build-nri-probe/Release/nri_gbuffer.vert.spv build-nri-probe/Release/nri_gbuffer.frag.spv --position-mode ray-plane --direct-shadow build-nri-probe/Release/nri_hybrid_direct_shadow.comp.spv build-nri-probe/Release/edge-gpu.pfm build-nri-probe/Release/edge-gpu.tsv
build-nri-probe/Release/rt_nri_vk_gbuffer_probe.exe tests/data/nri_shared_edge_direct_reversed.rt build-nri-probe/Release/nri_gbuffer.vert.spv build-nri-probe/Release/nri_gbuffer.frag.spv --position-mode ray-plane --direct-shadow build-nri-probe/Release/nri_hybrid_direct_shadow.comp.spv build-nri-probe/Release/reversed-gpu.pfm build-nri-probe/Release/reversed-gpu.tsv
build-nri-probe/Release/rt_nri_vk_gbuffer_probe.exe tests/data/nri_near_parallel_surfaces.rt build-nri-probe/Release/nri_gbuffer.vert.spv build-nri-probe/Release/nri_gbuffer.frag.spv --position-mode ray-plane --direct-shadow build-nri-probe/Release/nri_hybrid_direct_shadow.comp.spv build-nri-probe/Release/near-gpu.pfm build-nri-probe/Release/near-gpu.tsv
build-nri-probe/Release/rt_nri_vk_gbuffer_probe.exe tests/data/nri_two_area_lights.rt build-nri-probe/Release/nri_gbuffer.vert.spv build-nri-probe/Release/nri_gbuffer.frag.spv --position-mode ray-plane --direct-shadow build-nri-probe/Release/nri_hybrid_direct_shadow.comp.spv build-nri-probe/Release/multilight.pfm --no-visibility --shadow-segment offset-origin
```

The adjacency build uses an ordered edge map and costs `O(E log E)` CPU time for `E` triangle edges. Each fallback pixel checks at most the three neighbors of the ray-query triangle, so the per-pixel tie work no longer grows with total scene triangle count. Exact float endpoint keys can miss an authored shared edge if its two endpoint calculations round to different float values; non-manifold edges are rejected with a diagnostic. This validation is limited to these small scenes and one deterministic light sample; it does not establish parity for textured, curved, alpha-tested, or multi-light scenes. The GPU shared-edge run was under the Khronos validation layer with no reported VUID or synchronization messages. An earlier candidate-query attempt crashed in host code because a three-element image-barrier array was written with four inputs. There was no Vulkan device-lost report; after correction, the fixtures ran under the validation layer. The input image list now supplies the barrier array size, loop bound, and Vulkan barrier count from the same `std::size()` value.

## Same-process workload comparison

`--direct-benchmark N full.pfm full.tsv` runs both the hybrid and full-primary-ray variants in one process. They share one BLAS/TLAS and the same compute pipeline; two AB/BA warm-up pairs precede alternating measured pairs. `--benchmark-repeats K` repeats each mode K times between timestamp queries (default 32). A hybrid repeat includes G-buffer clear/raster, transitions, and shadow compute; a full-ray repeat records no raster pass and does not read back the G-buffer. The same output and visibility resources are reused, so the necessary WAW/resource barriers are included in the measured repeat. Timestamps exclude host waits, readback, file writing, and validation layers. AS build has separate GPU timestamps. CPU setup is reported separately through graphics-pipeline and command-buffer creation; process/instance/device startup and scene parsing happen before this timer.

On an RTX 4070 Ti / Vulkan 1.4, five measured pairs on `scenes/triangles.rt` show why the repeat count matters. With one dispatch per timestamp sample, the 512x384 ranges were 0.305–2.086 ms for hybrid and 0.302–2.230 ms for full-ray. With 32 repeats per timestamp sample, per-dispatch averages were:

| Image | Hybrid median (range) | Full-ray median (range) | AS build | CPU visibility mismatches | CPU PFM max abs. difference |
|---|---:|---:|---:|---:|---:|
| 64x64 | 0.030464 ms (0.029920–0.038016) | 0.024864 ms (0.007296–0.025248) | 0.073344 ms | 0 / 2252 | 1.13e-6 |
| 512x384 | 0.712992 ms (0.669536–0.724160) | 0.714560 ms (0.668320–0.726784) | 0.071296 ms | 0 / 110396 | 2.03e-6 |

At 512x384, the repeated batch narrowed the sixfold single-dispatch range to about 8% of the median, and the hybrid/full medians are indistinguishable at this sample count. The 64x64 workload remains too short and is dominated by fixed dispatch/resource-transition overhead; its full-ray range is still 3.5x. The layered 132-triangle fixture at 512x384 (32 repeats) measured 2.33–3.08 ms hybrid and 2.49–3.64 ms full-ray, with zero CPU visibility mismatches across 178176 rows and CPU PFM max difference `4.17e-7`. These are workload measurements for a single deterministic area-light sample, not an end-to-end renderer comparison. The benchmark driver is `tests/nri_vk_direct_shadow_benchmark.py`; it saves raw pair samples and parity checks in `benchmark-summary.json`.

## Vulkan プレビューから Light Mix を保存する

```powershell
python tools/hybrid_preview.py tests/data/hybrid_attribute_multilight.rt --backend vulkan --output out/preview.png --light-mix-dir out/mix
'{"light_overrides":{"1":[6,8,18]}}' | Set-Content -Encoding ascii out/color.json
python tools/light_mix_compose.py out/mix out/color.pfm --config out/color.json --stream
python tools/preview.py out/color.pfm --output out/color.png
```

保存先には新しいディレクトリを指定し、プレビュー画像はその外に置く。2行目以降は GPU 描画を行わない。
照明番号は manifest.json の index で、例では 2 灯目の放射輝度を線形 RGB で指定する。
消灯には `{"mute_lights":[1]}` を使う。設定を省くと元の色で合成する。

鏡・ガラス・環境光がない場合の既定は固定視点の直接光プレビューで、各面光源の固定点を 1 点評価する。照明の位置、形、遮蔽、材質の変更には再描画が必要。
rt-light-mix-v2 形式で各灯の単位白応答、元画像 beauty.pfm、非照明成分 remainder.pfm、環境光の寄与 environment.pfm を保存する。
カメラに直接映る発光面も対応する灯に含める。環境光がない場合の environment.pfm は黒になる。
通常は画素数×灯数の追加バッファを確保しない。保存時は可視性 TSV と排他で同じ binding を使い、
16 × 幅 × 高さ × (灯数 + 1 + 環境光があればさらに 1) バイトを必要とする。上限は 128 MiB とデバイスの maxStorageBufferRange の小さい方。

実機回帰試験は `python tests/nri_vk_light_mix.py --build-dir build`。
RTX 4070 Ti、64×64、2灯、補間法線と線形テクスチャを使ったシーンで、等倍・2灯目消灯・
2灯目を (12,0,12) から (6,8,18) に変更した合成と再描画の最大絶対差は各 1.20e-7 未満。
通常描画と保存時の beauty は画素一致した。速度は未測定。

### 拡散間接光を含める

```powershell
python tools/hybrid_preview.py tests/data/nri_indirect_light_mix.rt --backend vulkan --indirect-bounces 1 --indirect-samples 32 --output out/indirect.png --light-mix-dir out/indirect-mix
'{"light_overrides":{"0":[0,15,3]}}' | Set-Content -Encoding ascii out/relight.json
python tools/light_mix_compose.py out/indirect-mix out/relit.pfm --config out/relight.json --stream
python tools/preview.py out/relit.pfm --output out/relit.png
```

`--indirect-bounces` はカメラから最初に見える面の先で、追加の拡散反射を何回まで追うかを 1〜4 で指定する。
鏡・ガラス・環境光がない場合、省略時は直接光だけを描く。`--indirect-samples` は画素ごとの間接光の経路数で 1〜64、既定は 8。
カメラは画素中央の 1 サンプルで、manifest の spp は 1 のまま。追加の設定は indirect_bounces と indirect_samples に記録する。
保存なしでも同じオプションで描画できる。灯別レイヤーには直接光と全反射段の間接光を足し合わせるため、同じ灯の直接光と間接光を別々に調整する機能はない。

最初の拡散方向は画素ごとに平行移動した Hammersley 点集合、以降は経路と反射段ごとの疑似乱数から余弦加重で選ぶ。
二次以降の交差には Vulkan Ray Query を使い、補間法線と UV から反射率を求める。既定では各面で各灯の固定点を 1 点だけ評価し、遮蔽されていない寄与を単位白の応答に加える。
継続レイが光源に当たったときは直前の面で既に光源を評価しているので加算しない。非照明材質に当たった経路は remainder に入る。
光源色は経路選択に使わず、元の強度がゼロの成分も後で点灯できる。

レイヤー容量は反射回数や経路数によって増えない。拡散面の画素当たり、経路数 S、追加反射回数 B、灯数 L なら、
追加の交差探索は最大 S×B 回、追加の遮蔽判定は最大 S×B×L 回になる。高解像度や多灯では小さい設定から試す。
既定は光源の固定点だけを使う近似なので、大きな光源の半影や近接照明の偏りは経路数を増やしても消えない。
媒体は対象外。間接光は可視性 TSV とベンチマークには併用できない。

#### 実機検証

`python tests/nri_vk_indirect_light_mix.py --build-dir build` で RTX 4070 Ti、Vulkan 1.4、48×48、32 経路の比較を実行した。
2 灯を反射板に向け、床は直接光だけでは黒くなるようにした。反射板の反射率をゼロにしても黒になる。
反射板を 144×144 に分割した独立の中点積分でも、灯の中央だけを使う条件と床から反射板への遮蔽を揃えた。
1 回反射の各灯の画面平均 RGB の相対差は最大 0.135%、合成画像の赤成分の RMSE は 0.00588。
同じ 32 経路で初回も疑似乱数にした比較では RMSE が 0.03563 だった。単一シーン、固定した乱数系列での観察に限る。

| 再合成と同設定での再描画 | 線形 RGB の最大絶対差 |
| --- | ---: |
| 1 回反射、等倍 | 8.95e-8 未満 |
| 1 回反射、片灯消灯 | 1.50e-8 未満 |
| 1 回反射、色変更 | 3.73e-8 未満 |
| 3 回反射、色変更 | 5.97e-8 未満 |

直接光も届く 3 灯目を追加した試験では、1 回反射でその灯だけを選んだ合成が直接光のみの再描画と許容誤差 5e-6 以内で一致した。
フルレイ一次判定と Position Fetch を併用した 1 回反射の GPU 出力も通常のハイブリッド出力との差は最大 4.48e-8 未満。
速度比較、汎用の面光源積分や Mitsuba との一致は未検証。

### 鏡・ガラス・環境光の Light Mix

```powershell
python tools/hybrid_preview.py tests/data/nri_glass_env.rt --backend vulkan --output out/glass.png --light-mix-dir out/glass-mix
'{"light_overrides":{"0":[0,6,2]},"environment":[2,0,0.5]}' | Set-Content -Encoding ascii out/glass-edit.json
python tools/light_mix_compose.py out/glass-mix out/glass-edit.pfm --config out/glass-edit.json --stream
python tools/preview.py out/glass-edit.pfm --output out/glass-edit.png
```

鏡の例は `tests/data/nri_mirror_env.rt`。保存先には毎回新しいディレクトリを使う。
面光源の寄与は鏡面反射・透過後も元の灯に記録する。環境光は背景と反射・透過・拡散を通った成分を
一つの environment.pfm にまとめる。設定の environment は元画像への線形 RGB 倍率で、[0,0,0] で消灯する。
元がゼロの環境成分の復元、環境マップの交換や回転、屈折率・材質の変更には再描画が必要。

- `material surface mirror 0.8 0.6 0.4` は理想鏡面、`material clear glass 1 1 1 1.5` は空気とガラスの滑らかな境界。
  面の表裏から入射側を決めるため閉じたガラスは外向きに巻く。反射はフレネル式、屈折はスネルの法則で求め、
  透過時は放射輝度の屈折率比の二乗を掛ける。全反射では反射だけを追う。
- 最初にガラスが見え、経路が 2 本以上あり、反射率 F が 0 と 1 の間なら、反射と透過に最低 1 本ずつ配分する。
  それぞれの重みを実際の配分率で補正する。1 本の場合と次の境界からは確率 F で反射を選ぶ。
  拡散面で明示評価した光源への直撃は重複加算せず、鏡やガラスの直後に当たった光源は加算する。
- `env 0.2 0.4 0.8` は一定色、`envmap sky.pfm 2` は緯度経度形式の線形 RGB PFM を 2 倍する。
  水平は周期境界、垂直は端の画素に固定し、双線形補間する。環境光だけでも面光源なしで描画できる。
  環境はレイのミス時に評価し、明るい小領域に対する重点抽選は行わない。
- 鏡・ガラスありは既定で最大 4 区間、環境光のみの追加は 1 区間。経路数は既定 8、理想鏡と発光・非照明面だけなら 1。
  `--indirect-bounces 1..4` と `--indirect-samples 1..64` で変更できる。深さを使い切った先の寄与は切り捨てる。
  低水準の probe では `--no-visibility` を指定する。環境ありの保存領域は 1 画素当たり 16 × (灯数 + 2) バイト。
- 三角形と四角形を対象とし、粗い GGX、入れ子の異種誘電体、吸収や分散は扱わない。ガラスを横切る直線の影レイは遮蔽される。
  屈折面を通る光は実際にその方向へ進んだ経路でのみ拾うため、集光模様は低サンプルでノイズが残る。

#### 検証条件

`python tests/nri_vk_specular_light_mix.py --build-dir build` を RTX 4070 Ti、Vulkan 1.4 で実行。
色変更後の再描画と再合成で、線形 RGB の最大絶対差は鏡 0、ガラス 3.10e-6 以下、拡散→鏡→面光源 7.46e-9 以下、
一定環境と PFM 環境の倍率変更はともに 0。ガラスの試験は 33×25、64 経路、2 区間。
入射角 30 度、屈折率 1.5 で中央画素の反射率は理論 0.04152263、実測 0.04152262。
屈折先だけに置いた細い光源、ガラスから空気への 60 度の全反射、平行な板の表裏、背景の経度の継ぎ目も検査した。
Position Fetch 併用でガラスの一次判定をハイブリッドと全レイで比較し、最大絶対差は 2.99e-8 以下。
いずれも小規模な固定カメラの試験で、速度比較や Mitsuba との画質比較は含まない。

### 面光源と半影

```powershell
python tools/hybrid_preview.py scenes/softbox_blocks.rt --backend vulkan --area-samples 1 --output out/hard.png
python tools/hybrid_preview.py scenes/softbox_blocks.rt --backend vulkan --area-samples 64 --output out/soft.png
```

`--area-samples` はカメラから直接見える拡散面で各灯に向ける標本数。既定の 1 は比較用の従来の固定点を維持する。
2〜64 では画素・光源ごとにずらした Hammersley 点を使い、四角形は辺に沿って、三角形は平方根変換で面積一様に選ぶ。
遮蔽された点も分母に含める。Light Mix は標本の平均を灯別に記録するのでレイヤー数は変化しない。
間接経路の拡散面では経路・反射段ごとに面上の 1 点を選ぶ。低水準の probe では複数点のときに
`--no-visibility` が必要で、単一レイを前提にした TSV とベンチマークは併用できない。

`python tests/nri_vk_area_sampling.py --build-dir build` は 64×32 の受光面と遮蔽板を固定し、
光源平面の 256×128 中点積分と比較する。RTX 4070 Ti の線形赤成分の RMSE は 1 点から 64 点へ変更すると
四角形で 0.19239 から 0.00315、三角形で 0.08339 から 0.00366 になった。色変更後の再合成と再描画の差は
いずれも最大絶対差 2e-6 以内。一次拡散面での灯ごとの遮蔽判定は最大 1 回から 64 回に増える。
このシーンでの誤差比較で、速度や他のシーンでの改善幅は未測定。
