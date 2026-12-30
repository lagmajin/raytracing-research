# Resident Studio output and glass detail

Windows Release, RTX 4070 Ti, Junkshop normal.rt, 1920x1080, adaptive sample caps.
Median milliseconds from request through PNG close after warm-up, three sequential requests.
Startup excluded. These are Studio engine measurements with the previous Blender Filmic preset,
not Ray Studio GUI launch times. [Raw samples](measurements/studio-direct.json).

|API|cap|resident CUDA baseline (gpu)|shared VRAM + parallel PNG (direct)|direct + guide|
|---|---:|---:|---:|---:|
|DXR|12|512.62|415.38|424.80|
|DXR|48|1612.21|1516.19|1546.29|
|Vulkan|12|409.46|300.49|324.31|
|Vulkan|48|1213.33|1087.71|1138.24|

Use experiments/renderer-performance/bench_studio_png.py with the [previous setup](studio-png.md),
then add --direct --parallel and finally --albedo. The first two paths produced identical decoded
RGB8 in all four comparisons. Exporting a shared graphics buffer avoids staging the HDR film through
host RAM. Host synchronization remains. A following request could be submitted with previous OIDN
work pending in both five-frame tests. This does not establish simultaneous execution on SMs.
The roughly 0.26 ms download is just the final CUDA RGB8 copy. PNG stripe encoding trades CPU
workers and potentially larger files for lower latency.

The optional guide accumulates a grayscale surface cue through specular paths in an existing
fourth channel. Small meter markings survive denoising better, but the guide changes other pixels
too (peak RGB8 change 46 at 12 and 48 at 48). MAE against the earlier CPU OIDN/Blender output
rises from about 0.33 to 1.17/1.14. That reference is itself denoised, not ground truth.
No coordinate masks, object names or painted text are used for this guide.
