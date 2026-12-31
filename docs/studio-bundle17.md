# Studio shared fiber shadows and adaptive stopping

Same [17-source Studio protocol](studio-hair17.md), normal.rt and normal.wfl, RTX 4070 Ti 621.47, MSVC Release on Windows, 1920×1080, adaptive 12 spp setting, depth 4, seed 42. No denoiser. Production with GPU memory Auto. Both backends keep the [existing shadow group widths](studio-wfl17-stages.md). [All measurements](measurements/bundle17.csv).

## Scope of the alternatives

Use tools/render.py --fiber-shadow with offline WFL GPU beauty. All variants use the same sampled emitter distribution.

- shared-dsm publishes partially transmitting primary shadow segments to a hashed map of sampled light position and octahedral ray direction. The preceding shade dispatch clears owners. Atomic maximum selects one deterministic record per occupied cell. Dispatch barriers separate publication from later bounce reads, including reads by other pixels. Validate endpoint, direction and range after lookup. Two light-relative knots describe the nearest and farthest strand. Inside the bundle or on a miss trace normally. No sharing across samples or frames. This is sparse, not a dense map per light.
- bundle adds a second, coarser cell level. The spatial pitches are 0.002 and 0.008 scene units with 0.001 and 0.002 validation radii. Each cell represents one observed segment. Estimate extinction as -log(T)/span and apply Beer attenuation to the covered depth within a sufficiently thick span. This assumes uniform density in the span. Thin geometry, neighboring silhouettes and holes violate that assumption. Both maps are approximate. The allocation for the three float4 records plus owner tables is about 110.74 MiB on DXR and 126.56 MiB on Vulkan. A matching final frame does not establish a nonzero hit rate.
- pixel stops the native strand query when residual transmission times the largest absolute RGB contribution is at most 1e-6 / (samples × depth). Transmission must be nonincreasing and common to all channels. For one direct estimate per vertex, and a fixed set of path samples, multiplying by the sample count at retirement and summing over depth gives at most 1e-6 per linear channel before filtering in real arithmetic. This does not bound path changes, a different adaptive stopping time, the display transform or floating-point accumulation.
- stable tightens this cutoff to the previous FP32 rounding budget for early samples, previous quiet decisions and near-threshold variance (within 1.5 times the squared-error boundary). It leaves Welford updates and the convergence tolerance intact. This is a guard, not a proof of equal stopping times.
- bundle-stable combines the two-level map and the guarded cutoff. The cutoff bound does not apply to map hits.

A, B and C are separate launches per variant. Each process keeps resources resident across six frames. Use the median of GPU intervals 2–6 per launch, then the mean of both launch medians for each confirmation pair. Peak dedicated process memory is the maximum WDDM observation over the process including setup (10 ms sleep plus query overhead, brief peaks may escape). Compare the final linear PFM with the first control per API per batch. The RGB8 preview uses nonnegative x/(1+x) and sRGB encoding. No scene-name checks.

## Reproduction and decisions

Run experiments/renderer-performance/bench_wfl_stages.py with scene, fresh output directory and these arguments. In the harness auto denotes the previous GPU memory Auto reference with the default fiber path. selected exercises the new fiber Auto setting.

- A — resident auto shared-dsm bundle pixel stable bundle-stable auto
- B — resident auto stable stable auto
- C — resident auto selected selected auto

|B|Reference ms|Stable ms|Max peak MiB, reference / stable|Max absolute RGB|Linear RMSE|Changed display pixels|
|---|---:|---:|---:|---:|---:|---:|
|DXR|217.83|210.85|1014 / 1014|1.19e-7|1.19e-10|0|
|Vulkan|226.44|229.55|1483 / 1422|2.98e-8|8.62e-11|0|

DXR saved 3.2%. Vulkan regressed 1.4%. A Vulkan reference launch also measured 1419 MiB. No consistent memory improvement. Ray Studio Fiber shadows Auto selects stable for offline Production WFL DXR beauty only and retains the previous Vulkan path. Explicit default retains the old path on both. CLI defaults, interactive rendering, CPU, guides and Light Mix are unchanged.

Screen A shared-dsm and bundle matched each reference, cost 1125 MiB on DXR and 1545 MiB on Vulkan and did not reliably improve time. Cache hit rate unmeasured. The unguarded pixel rule cut DXR to 197.68 ms and Vulkan to 212.04 ms but 23 and 62 pixels exceeded 1e-6 final error respectively. Both maxima occurred at array coordinate x=1323, y=443, where a near-zero reference became 0.0623 / 0.0591. The convergence test distinguishes a zero mean from a positive mean before eight samples. This is a possible amplification mechanism, not proven causal. The stable rule removed these large deviations. Combined mode did not justify the added memory.

Only this static scene and seed tested. No time guarantee under contention. Main issue #138 and sub1 #22 at 95d5da7 unchanged. No new external implementation used.

Batch C confirmed the selected shader through native logs. DXR 214.14 to 211.65 ms (1.2% faster). Vulkan 228.34 vs 241.87 ms despite identical 128-thread settings. This variability limits attribution of small timing differences.
