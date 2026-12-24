# Integrated emission AOV

`rt_render scene.rt output.pfm spp seed max_depth --emission-aov emission.raw`
writes directly visible emission alongside the beauty image. The raw file is
headerless, top-to-bottom, interleaved RGB, little-endian float32. Dimensions
match the beauty PFM. Each sample contributes the material color only when
its first intersection is a front-facing light. Reflected, refracted and
indirect emission are excluded. Samples are averaged using the same per-pixel
sample count as the beauty image. The AOV follows the selected camera sampler
and seed, including non-Sobol samplers.

The renderer rejects participating media, edge pilots, emitter control
variates, capture rounds, and Embree primary packets with this option.
The first three can change sample interpretation or beauty composition,
and primary packets use a separate tracing path. Ordinary scalar primary
rays and shadow packets are supported. The output file is written after
rendering and its I/O is excluded from resident render timings.

## Reproduction

From the repository root, after building the Release renderer

```sh
python tools/check_emission_aov.py build-x64/rt_render.exe
python tools/check_emission_aov.py build-x64/rt_render.exe --reference build-x64/oidn_emission.exe --bench 6
```

The optional reference is the separately built `tools/oidn_emission.cpp`
executable. The check uses Cornell at 16 spp, seed 42, camera and path Sobol,
depths 1 and 5, and verifies byte-identical beauty, finite nonnegative
emission bounded by beauty, and optional byte equality with the independent
first-hit tracer. The benchmark alternates modes between blocks and reports
medians of seven resident renders per block. It excludes file output and
scene construction. Run on an otherwise idle machine for meaningful timings.

In one Windows x64 Release run, six alternating blocks yielded baseline
medians of 100.18, 98.99, 96.50, 86.03, 85.08, 90.32 ms and AOV medians of
95.52, 85.71, 95.93, 84.30, 86.54, 91.32 ms. The median paired ratio was
0.987. Run-to-run variation was substantial, so no speedup or overhead is
established by this small scene. Integration removes the separate primary-ray
traversal required to produce the reference AOV.
