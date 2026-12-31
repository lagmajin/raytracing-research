# Studio luminance audit after linear input decoding

Reproduce [the input comparison](studio-linear-input.md) on b82b51b and
the current build with newly exported atlases. Rebuild the path wave
shaders for both APIs, including light layers. Same frame, 17 active lamps,
1920x1080, 12 requested spp, four vertices, seed 42 for Studio, Filmic
and source curves. Reused the previous Cycles 12 spp reference and passes.
RTX 4070 Ti, 621.47, Release. No exposure changes, named material overrides
or position tests. Measurements are for this scene and seed only.

## DXR ablation

|Configuration|Mean linear Y|RGB MAE|
|---|---:|---:|
|Previous production|.035289|.032522|
|Disable indirect history and local route|.032778|.034378|
|Disable only local route|.035289|.032522|
|Disable texture compression and local route|.035287|.032518|
|Reciprocal filter prototype, original adaptive stop|.042815|.033449|
|5x5 reciprocal filter, minimum batch, old atlas|.044893|.031005|
|New atlas, sampled dielectric direct lobe|.047574|.032697|
|New atlas, both direct lobes|.047574|.031297|
|Cycles|.051223|0|

The original history filter actually helped versus disabling history alone.
The old adaptive resolve capped spikes and weighted dark and bright
neighbors differently. Its net loss relative to the unfiltered layer mean
was .007526 (54% of the original gap). The new Studio indirect resolve
uses immutable means and symmetric depth, normal and color weights. Each
pixel exchanges at most 1/24 of its difference per neighbor. Opposite
terms cancel in real arithmetic without normalizing by surviving neighbors.
This replaces the prior defocus/history blend for this route. Pixel sums
can still differ in floating point. Frame means matched unfiltered layer
captures within 1e-8 here. Conservation does not guarantee low variance.

Studio now keeps the first 16 samples live when requested, so nominal
12 spp actually traces more paths than the former adaptive budget. This
addresses premature stopping on rare lights at a time cost. Compared with
the former unfiltered mean the additional Y was .002079. Atlas and BSDF
changes added a further .002680. These are ordered differences, not
independent error estimates.

## Principled subset

Use the active directly connected Principled where available. Bake scalar
image luminance, image-driven grayscale ColorRamp, constant IOR and
specular level, and active-UV tangent normal strength. The spare diffusion
tile stores dielectric F0 and normal XY on non-SSS atlases. Old zero tiles
retain the old lobe behavior. Re-export to enable the new channels.
Mapped nonmetals previously took the Lambert branch alone. Evaluate
both responses for explicit lights and sample the continuation interface
by view Fresnel with reciprocal weighting. This remains an approximation
using existing GGX compensation and triangle tangents, without full node
evaluation, matched Cycles SSS, or exact multiple scattering.

## AOV means and output errors

|Source|Direct|Indirect|Other|Total|
|---|---:|---:|---:|---:|
|Cycles|.045278|.005362|.000583|.051223|
|DXR|.042200|.004269|.001104|.047574|
|Vulkan|.042200|.004265|.001105|.047571|

|API|Linear MAE|Linear RMSE|Display MAE|Display RMSE|GPU ms before / after|
|---|---:|---:|---:|---:|---:|
|DXR|.031297|.093147|17.386|27.040|102.27 / 125.66|
|Vulkan|.031294|.093138|17.386|27.039|128.97 / 150.35|

Single GPU intervals. CLI to PFM took 4.25 / 8.62 s excluding export
and development. No speedup. Linear RMSE regressed from .08890 / .08889.
DXR peak channel rose from 14.83 to 42.67. The remaining 7.1% mean deficit,
highlights, hair, temporal stability, and higher-spp convergence are open.
The old atlas with the new filter had slightly lower MAE than the new
material model. A single noisy reference cannot establish bias per pixel.
