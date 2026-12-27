# Render region for CPU and DXR

`rt_render` and `rt_dxr` accept `--region X Y WIDTH HEIGHT` to render only a rectangle in the scene's original image coordinates. `X,Y` are zero-based top-left pixel coordinates. Width and height must be positive and the rectangle must fit inside the scene resolution.

```powershell
build/rt_render.exe scenes/cornell.rt out/roi-cpu.pfm 64 42 6 --region 320 180 640 360
build/rt_dxr.exe scenes/cornell.rt out/roi-dxr.pfm 64 42 6 --region 320 180 640 360 --no-stats
```

The output keeps the full scene resolution. Pixels outside the region stay black, and the render JSON records the requested rectangle. The camera basis, aspect ratio, pixel indices, and per-pixel random seed remain those of the full image. Therefore pixels inside a region render match the corresponding pixels from a full render with the same settings and seed. The PFM is not cropped to the region dimensions. DXR also writes miss IDs outside the region for probe 7, and clears denoise AOV planes there.

For fixed samples per pixel, the primary-ray count is reduced from `W×H×spp` to `width×height×spp`; the avoided primary rays are `(W×H - width×height)×spp`. This does not include scene loading, BVH construction, image allocation, or the outer loop that visits pixels. It is a count of avoided samples, not a measured speedup. The output canvas remains `W×H`.

The first version rejects edge-pilot and motion-render modes on CPU. DXR supports ordinary single-frame inline tracing, probe 7, and denoise AOV output; modes that reuse its dispatch group constants, including Light Mix, environment NEE, temporal rendering, wavefront, spectral paths, and specialized raygen, are rejected. This keeps the region contract independent of those mode-specific control layouts.

## CPU measurement

An alternating paired timing on a copied Cornell scene at 256×256, 24 spp, depth 5, and one worker used seeds 1201–1205. A 128×128 region covers 25% of the frame. The JSON `render_ms` medians were 1829.02 ms full-frame and 516.709 ms for the region: 28.25% of the time, or 3.54× by the ratio of medians. The median of the five paired full/region ratios was 3.43×. Primary rays decreased exactly from 1,572,864 to 393,216.

External process wall-time medians, including process start, scene parse, and output writes, were 1843.807 ms and 532.692 ms (3.46×). The JSON does not record total wall time. Its `build_ms` was only 0.014–0.028 ms for this small eight-primitive scene; this is not representative of large scene setup. The renderer still allocates a full-frame output and visits the outer pixel loop, so the timing ratio can shrink when scene loading, BVH construction, or fixed output costs dominate. These are CPU measurements for this workload, not a DXR performance measurement.

Redshift's command-line renderer exposes a crop rectangle as offset X/Y and crop width/height, which motivated keeping the pixel rectangle explicit in the CLI: [Redshift command-line options](https://help.maxon.net/r3d/maya/en-us/Content/html/The%2BredshiftCmdLine%2Btool.html).
