# Neural rendering probes

Run `python experiments/renderer-performance/neural_probes.py` with NumPy.
Deterministic random hidden ReLU projections and ridge-fitted output.
The first printed shader block regenerates the weights of wfGuide.
No vendor SDK. Only the guide and existing neural_filter.md denoiser
are in the GPU renderer.

## Learned proposal

--path-guide enables Wavefront optics and replaces the fixed 25 percent
wood coat proposal probability with a 12-unit prediction from view
cosine, luminance and roughness-adjusted alpha. Trained on a uniform
lighting Fresnel energy proxy, not incident scene radiance. Held-out
proxy MAE .22374 to .05300. Both proposals keep support. Use the same
mixture PDF in continuation throughput, emitter hits and light MIS.
One prediction per wood shading event shared across both directions.

Grey Room, RTX 4070 Ti 621.47 Release, 1920x1080, conditions of
[split resolve](../../docs/aesthetic/grey-room.md#neural-and-split-wavefront-resolve),
6 spp both filters, fixed / guided / guided / fixed, independent DXR
64 spp linear RGB reference. DXR dispatch ms 182.6/185.5/197.7/195.2,
MAE .008713 to .008573. Vulkan workload ms 755.5/714.0/640.8/697.3,
MAE .008862 to .008725. Two runs per variant and one sampling sequence
cannot establish a variance or speed win. Bedroom lacks tagged wood.
Odd queue and guide parity tests passed on both devices' API paths.
No CPU renderer or Mitsuba comparison in this experiment.

## Offline synthetic tests only

96 hidden units. Random 75/25 split by generation order except texture.
No GPU acceleration or generalization to room scenes established.

|Task|Domain|Result|
|---|---|---|
|Radiance cache|Fixed source, receiver xy, one bounce from a diffuse patch, 20x20 midpoint labels|mean baseline MAE .02491 to .000351|
|Light transport|Same patch, varying source xy|.02797 to .00497|
|Material|Scalar yarn body, no sheen|.23606 to .00286|
|Texture|128 square RGB8, known grain frequency, all texels fitted|49152 to 1734 model bytes, MAE .00948|
|Visibility|Sphere between emitter and receiver|54 light leaks and 79 false occlusions in 2048|
|Intersection|First sphere hit on known hits only|segment parameter MAE .01330 on 553 hits|

Texture count excludes decoder code, frequency constants and working
memory. FP16 weights rounded then evaluated in double. No mip filtering.
The analytic cloth body is cheaper than this network. Retain exact
visibility and intersection. The cache is an offline regression probe,
without online updates, recursive training or general scene support.
