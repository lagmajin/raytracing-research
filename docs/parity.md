# Direct lighting across DXR, Cycles and Mitsuba

How close are three estimators when given the same flat triangles and a small light next to the camera? This is a regression test for direct visibility and sampling. It is not a Blender Open Data score or a test of production material fidelity.

## Findings

Cycles had the lowest error on all three scenes at 8 samples per pixel. Classroom has higher absolute errors and a brighter foreground than Kitchen. In a pilot run, allowing one extra diffuse bounce in Cycles raised Kitchen mean RGB from 0.04812 to 0.07525. Matching the path families mattered more than matching the integer depth parameter.

| Scene | Engine | Process seconds ↓ | RGB RMSE ↓ | Block SSIM ↑ |
|---|---|---:|---:|---:|
| Junkshop | DXR | 15.1485 | 0.000839 | 0.999288 |
| | Cycles | 3.1833 | 0.000557 | 0.999684 |
| | Mitsuba | 0.6548 | 0.000838 | 0.999291 |
| Classroom | DXR | 3.5627 | 0.065863 | 0.893685 |
| | Cycles | 1.3563 | 0.038196 | 0.924303 |
| | Mitsuba | 0.5114 | 0.064578 | 0.896937 |
| Kitchen | DXR | 6.8292 | 0.002968 | 0.993903 |
| | Cycles | 1.8295 | 0.001942 | 0.997347 |
| | Mitsuba | 0.5056 | 0.002985 | 0.993861 |

[Raw times and image metrics](parity-results.json) · [Scripts](../experiments/parity) · [Artwork credits and licenses](gallery/README.md)

Windows, RTX 4070 Ti, driver 621.47. DXR Release 4345ad6, Blender 5.0.1 Cycles OptiX, Mitsuba 3.9.1 CUDA RGB. Each time is the median of three fresh processes in rotated order, after offline conversion. The OS file cache was not flushed. These small samples do not characterize tail latency.

**Timing boundary.** Start a process, load prepared geometry, build acceleration structures, render and write output, then exit. DXR parses text and writes PFM plus metadata. Cycles and Mitsuba load binary arrays. Cycles also saves and reads EXR before exporting NumPy. These are actual costs of these adapters. They do not rank GPU kernels. Median DXR dispatch alone was 13.28 ms on Junkshop, 3.58 ms on Classroom and 5.01 ms on Kitchen. Equivalent isolated GPU counters were not collected for the other engines. The next useful test is a binary input path for DXR with separate parse and upload timers.

### Repeat run

A [second complete run](parity-repeat.json) using the logging wrapper reproduced every RMSE and SSIM above to six decimals. Process medians changed, especially for the text loader. Keep the runs separate because background load and clocks were not controlled.

| Process median (s), repeat | DXR | Cycles | Mitsuba |
|---|---:|---:|---:|
| Junkshop | 16.1443 | 3.4813 | 0.6746 |
| Classroom | 4.1281 | 1.4178 | 0.5590 |
| Kitchen | 6.8522 | 1.9308 | 0.5397 |

## Read the images

Each tile is 960 × 540. Top left is DXR, top right Cycles, bottom left Mitsuba, bottom right the separate Mitsuba 256 spp reference. The preview clips to [0,1] and uses a common power of 1/2.2. Scores use unclipped linear buffers. The gallery shows a different workload.

![Junkshop direct light](gallery/junkshop-comparison.png)
![Classroom direct light](gallery/classroom-comparison.png)
![Kitchen direct light](gallery/kitchen-comparison.png)

## Controls and limitations

- Same exported geometry, centered pinhole, horizontal field of view, flat shading, diffuse reflectance 0.6, black background and one 0.5 × 0.5 rectangular emitter of radiance 45 just behind the eye. Triangles with cross-product length at most 1e-10 are filtered before dispatch. Float reconstruction can still move an edge.
- The adapters use only exported triangles or identity-transformed OBJ meshes. No original light rigs, glass, hair curves, textures, smooth normals, indirect diffuse bounces, depth of field, denoising or adaptive sampling. DXR and Mitsuba depth 2, Cycles max bounces 0. Different samplers, intersection tolerances and MIS strategies remain.
- Seed 42 at 8 spp, reference seed 113. Equal seeds do not imply equal random sequences. One measured image per engine, not a multi-seed variance study. Mitsuba is a noisy reference that shares code with one contestant. Compare within each scene. Dark pixels can dominate the score.
- RMSE uses every RGB value. SSIM is a custom non-overlapping 8 × 8 luminance metric with Rec.709 coefficients, population moments and constants 0.01² and 0.03². It excludes the final four rows. No exposure fit or registration. No equal-quality speedup is claimed.

## Reproduce

Build rt_dxr with Windows SDK and DXC in build-hybrid-preview-dxr/Release. Use the [Junkshop export with --nodes](path-stream.md), [Classroom default geometry export](classroom-benchmark.md) and [Kitchen export](interior-bvh.md). Point the commands at your local exports. Use Python with NumPy and Pillow, plus a CUDA-capable Mitsuba environment. The Blender adapter runs in the Blender executable. Use trusted local files only.

~~~powershell
cmake -S . -B build-hybrid-preview-dxr -DRT_ENABLE_DXR=ON
cmake --build build-hybrid-preview-dxr --config Release --target rt_dxr
python experiments/parity/prepare.py out/interiors/junkshop/junkshop.rt out/parity/junkshop
python experiments/parity/prepare.py out/classroom/room.rt out/parity/classroom
python experiments/parity/prepare.py out/interiors/kitchen/kitchen.rt out/parity/kitchen
$env:BLENDER = 'C:\path\to\blender.exe'
$env:MITSUBA_PY = '.venv\Scripts\python.exe'
python experiments/parity/run.py
python experiments/parity/analyze.py
~~~

Inspect out/parity/results.json and each scene's comparison.png. The scripts overwrite prior runs under out/parity. Re-exporting with a different Blender version can change tessellation. The bundled CPU smoke test does not run this GPU benchmark.
