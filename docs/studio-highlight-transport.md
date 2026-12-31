# Studio highlights and indirect light against a 256 spp reference

RTX 4070 Ti, driver 621.47, Release, Junkshop frame 1, 1920x1080,
17 analytic lights, native cylinders, 12 spp Studio seed 42 depth 4,
oriented64 and automatic fiber shadows. Same exported scene and Filmic
settings as [the previous comparison](studio-principled-transport.md).
Reference is now 256 spp OptiX in Blender 4.3, depth 3, fixed samples,
no denoiser (16.08 s including EXR write). This changes the reference
for **both** versions. Compare against 1a088b4, not the previous 12 spp
error table. No scene-name, position, exposure or light color override.

Use the [transport procedure](studio-linear-input.md) with --samples 256
for blender_reference.py --passes. Extract Completo.Combined RGB as
cycles.exr using compare_studio_transport.cycles, then use the same
compare_blend_view.py on each beauty folder. Run the following in
experiments/renderer-performance for each pair of captures:

~~~text
python compare_studio_tails.py cycles.exr BEAUTY_DIR TRANSPORT_DIR
python compare_studio_transport.py passes.exr TRANSPORT_DIR --layer Completo
~~~

## Measurements

|Linear means|Direct|Bounced|Other|Total|Blue, left third of final film|
|---|---:|---:|---:|---:|---:|
|Cycles|.045202|.005364|.000582|.051148|.060754|
|DXR old|.042200|.004269|.001104|.047574|.054437|
|DXR new|.044939|.004429|.001106|.050474|.057870|
|Vulkan old|.042200|.004265|.001105|.047571|.054442|
|Vulkan new|.044939|.004423|.001107|.050470|.057877|

World strength is zero. The upper left third by third already had mean
blue .09104 vs .09091. Across the entire left third DXR direct blue was
.05288 vs .05913, now .05619. A global blue gain would hurt the top.
Studio layers separate explicit lights by vertex. Emissive hits and
unassigned energy remain in Other, unlike the Cycles lobe decomposition.
The remaining indirect deficit is about 17.4–17.5%, not explained away by
a close total. No claim of equal noise, converged GI or matching hair.

|Film|Linear MAE|Linear RMSE|Peak RGB|Excess pixels|Display MAE (8 bit)|
|---|---:|---:|---:|---:|---:|
|DXR old|.019655|.074869|42.67|1003|9.748|
|DXR new|.017147|.056641|9.53|548|8.473|
|Vulkan old|.019652|.074857|42.68|1001|9.748|
|Vulkan new|.017143|.056586|9.53|547|8.473|

Excess means at least one linear channel exceeds the reference by more
than 1. A noisy reference cannot label individual fireflies reliably.
Absolute drift in each channel mean between raw layer beauty and resolved
film stayed below 3e-11. Conservation applies to the spatial operation,
not the BSDF approximation or a particular roulette realization.

## Decisions

- The 5x5 reciprocal filter tests the brighter endpoint's normalized
  second moment when contrast exceeds 8:1. A dominant sample can share
  energy even across a guide discontinuity between valid hits. Both
  endpoints use identical weights, bounded by 1/24. This can halo rare
  real highlights. An early DXR filter test reduced RMSE to .058315
  while mean Y stayed .047575. Offsetting rays on the unperturbed normal
  alone changed mean Y by less than .000002.
- Reduce grazing diffuse attenuation on rough dielectrics using gloss
  in the Schlick approximation. This is a heuristic, not exact Cycles
  multiple scattering. Avoid evaluating an unused sampled direct lobe.
- After direct lighting use a separate hashed random dimension to thin
  low-throughput non-fiber surface continuations. Surviving throughput
  divided by survival probability has unchanged conditional expectation
  under independent uniform draws. DXR RMSE before roulette was .056579.
  The increase to .056641 buys time. Only one seed and static frame tested.
- Literature review: [adaptive median of means](https://diglib.eg.org/server/api/core/bitstreams/667856b1-32c6-4cd6-a288-1b246e526ae1/content)
  and [EARS](https://graphics.cg.uni-saarland.de/papers/rath-2022-ears.pdf).
  We retain arithmetic means and use existing Welford moments and a
  throughput rule, not grouped medians or trained cost allocation.
  No third-party code incorporated.

## GPU timing

Recompiled the previous and current production shader variants with
the same build flags. Alternated old/new/new/old/old/new and reversed
API order every round. Last PFM of each variant was checked against
its quality capture. Single-dispatch GPU intervals, excluding export,
AS build, readback and display. No claims about tail latency.

|API|Previous ms|Current ms|Median reduction|
|---|---|---|---:|
|DXR|114.610, 113.642, 116.063|91.220, 93.957, 91.583|20.1%|
|Vulkan|147.639, 150.508, 146.995|113.746, 109.501, 112.090|24.1%|
