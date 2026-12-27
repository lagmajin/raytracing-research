# CPU render region

`rt_render --region X Y WIDTH HEIGHT` renders only a rectangle in the scene's original image coordinates. `X,Y` are zero-based top-left pixel coordinates. Width and height must be positive and the rectangle must fit inside the scene resolution.

```powershell
build/rt_render.exe scenes/cornell.rt out/roi.pfm 64 42 6 --region 320 180 640 360
```

The output keeps the full scene resolution. Pixels outside the region stay black, and the render JSON records the requested rectangle. The camera basis, aspect ratio, pixel indices, and per-pixel random seed remain those of the full image. Therefore pixels inside a region render match the corresponding pixels from a full render with the same settings and seed. The PFM is not cropped to the region dimensions.

For fixed samples per pixel, the primary-ray count is reduced from `W×H×spp` to `width×height×spp`; the avoided primary rays are `(W×H - width×height)×spp`. This does not include scene loading, BVH construction, image allocation, or the outer loop that visits pixels. It is a count of avoided samples, not a measured speedup. The output canvas remains `W×H`.

The first version rejects edge-pilot and motion-render modes because they have separate preview or frame scheduling paths. Other render settings keep their normal behavior inside the rectangle. This option is a CPU feature; DXR has no matching CLI option yet.

Redshift's command-line renderer exposes a crop rectangle as offset X/Y and crop width/height, which motivated keeping the pixel rectangle explicit in the CLI: [Redshift command-line options](https://help.maxon.net/r3d/maya/en-us/Content/html/The%2BredshiftCmdLine%2Btool.html).
