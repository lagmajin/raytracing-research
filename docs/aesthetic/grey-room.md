# The Grey & White Room

[Wig42, The Grey & White Room](http://www.blendswap.com/blends/view/75795),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Mitsuba export
from [Benedikt Bitterli](https://benedikt-bitterli.me/resources/).
[Download living-room.zip](https://benedikt-bitterli.me/resources/mitsuba/living-room.zip)
and keep it outside version control. Changes include approximate materials,
leaf geometry, HDR display processing and denoising. Retain this credit
when sharing the renders. This is a scene-specific experiment.

Use Python with NumPy, Pillow, OpenCV with EXR support, OpenColorIO 2.6
and a fresh output directory. The archive hash is checked before extraction.

~~~powershell
python experiments/aesthetic/grey_room.py --archive out/grey-room/living-room.zip --output out/grey-compare --dxr build-hybrid-preview-dxr/Release/rt_dxr.exe --oidn out/oidn251/oidn-2.5.1.x64.windows/bin/oidnDenoise.exe
~~~

Both images use the supplied camera and HDR sky, 1920×1080, 1024 spp,
seed 42, depth 10, environment NEE, roulette from depth 4, compact mesh,
no counters, OIDN 2.5.1 CPU, linear exposure 1.5 and ACES 2 SDR.
The left image in comparison.png and details.png is the original conversion.
Separate before.png and after.png preserve full resolution.

- Only the four leaf meshes use the source opacity mask. Flip OBJ V to
  match image rows, subdivide three times, interpolate positions, UVs and
  normals at the 0.5 contour and use tinted varnish as a waxy surface
  approximation. This cutout works in reflections and shadows. It misses
  sub-grid details and does not simulate leaf transmission.
- After denoising, map linear luminance Y above 0.95 to
  0.95 + 0.45 log(1 + (Y − 0.95)/0.45). Scale RGB together before ACES.
  This affects all highlights including the floor. The sky comes from
  the original EXR. Already clipped SDR inputs cannot recover it.

Release DXR, RTX 4070 Ti, baseline executable from 62382af. The before
PNG matched the previous conversion byte for byte. Pixels with all three
8-bit channels at least 250 fell from 87,925 to 0. With only leaf changes
the count was 87,910. Exact white went from 41 pixels to 0. Finite PFM
values in both runs. Leaf triangles rose from 3,264 to 233,920. Dispatch
was 5694 vs 5928 ms in one pair, excluding preparation and postprocessing.
No CPU renderer or Mitsuba reference comparison.
