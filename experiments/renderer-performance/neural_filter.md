# Neural kernel mixing experiment

Optional Python/CuPy postprocess for linear RGB PFM. Uses NumPy and a CUDA
installation compatible with CuPy (tested with CuPy 14.3.0). No change to
DXR/Vulkan shader defaults. From the project root:

```
python experiments/renderer-performance/neural_filter.py grey8.pfm mixer.npy train.pfm --train-target grey64.pfm
python experiments/renderer-performance/neural_filter.py bedroom8.pfm mixer.npy result.pfm --reference bedroom64.pfm
```

Use --edge-weight 15 when training a second model to emphasize high-pass
reference residuals. Input is nonnegative linear radiance. Each pixel mixes
identity, 3x3 and 5x5 averages in log(1+10 RGB) with shared RGB weights.
Eight luminance features feed 12 ReLU units and a softmax. 147 FP32 parameters.
The CUDA inference kernel avoids exporting the 17 floats/pixel used in training.
The output is biased and may lose both bright detail and mean radiance.

## RTX 4070 Ti, 1920x1080, four vertices, path-wave

Train on Grey LED optics, DXR 8 spp seed 42 vs 64 spp seed 212860928,
2000 Adam updates at batch 8192. Evaluate on Bedroom, never included in
optimization. Same DXR seeds and unmodified scene. Reference has residual noise.
For Vulkan use the same DXR reference as a cross-backend proxy. Bedroom
was inspected while selecting the edge variant, so further scenes are needed.

| Bedroom DXR | linear MAE | display MAE | edge contrast |
|---|---:|---:|---:|
| 8 spp | .16911 | 16.19 | 24.88 |
| 16 spp | .13114 | 12.19 | 20.15 |
| 8 spp log box 3 | .11393 | 9.02 | 6.65 |
| 8 spp log box 5 | .13553 | 8.92 | 3.15 |
| 8 spp learned | .08474 | 8.12 | 7.64 |
| 8 spp edge training | .09100 | 8.55 | 9.62 |
| 64 spp reference | 0 | 0 | 21.81 |

ACES exposure multiplier 3, RGB8. Contrast is mean absolute gray residual
against a 5x5 Gaussian sigma 1.1 on the mask where the reference residual
exceeds 12. Noise also adds contrast. Bedroom mean linear channel dropped
2.130 to 2.095. Vulkan linear MAE .16954 to .08489. CUDA kernel medians
after one warmup, 21 events, 1.40 ms DXR input and 1.42 ms Vulkan input.
DXR 8 spp dispatch 413.65/416.07 ms and 16 spp 820.02/845.98 ms.
Separate measurements exclude IO, host transfers, shader setup, training,
and JIT. No end-to-end speed claim. Existing guided denoiser, CPU/Mitsuba
and moving views were not tested. Keep experimental until fine detail improves.
The camera reference update on vignetting surrogates was reviewed separately.
