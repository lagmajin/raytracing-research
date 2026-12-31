# Local direction budgets for native hair

DXR and Vulkan share a CPU build policy. Use --fiber-blas adaptive for a local choice or oriented16 / oriented32 for controls. Rendered rays and the existing API-specific shadow policy are unchanged. The profile selector can compare all three modes, including the cost of tracing additional TLAS instances. It does not measure CPU build time.

For each spatial leaf with n segments, compute mean segment length L, the three midpoint extents E, and the second moment M of unit tangents. Crowding is n times the product of L/(L+E) over axes, with a denominator floor for degenerate input. Direction spread is max(0,1-sum(M_ij squared)), invariant under strand reversal. The score is spread times the cube root of crowding. This estimates work heuristically, not physical optical depth.

Trial A used thresholds 0.25 and 0.70 times the median. All 13 leaves chose 32, giving the same counts as fixed 32. B and C take the larger of those thresholds and the sorted scores at floor(N/8) and floor(N/3) respectively for N leaves. Equal scores stay together. Small leaves (<512 or <1024) and near-parallel tangents limit subdivision. Empty clusters are omitted. No scene name or GPU identifier enters the score.

## Reproduction

Windows MSVC Release, GeForce RTX 4070 Ti 621.47. Junkshop normal.rt with WFL studio_sources=17, 1920x1080, adaptive 12 spp setting, depth 4, seed 42, no denoiser. One upload per process. Each timing is the median of GPU timestamps for frames 2-6, excluding construction, first frame, readback and file saving. Dedicated WDDM process peaks sampled around every 10 ms include setup, so brief spikes can be missed. Linear RGB compared with the same-API single BLAS result at the final frame. Shadow candidates are procedural callbacks in a separate diagnostic launch, not all RT node visits. Check fine/local/dense for fixed 16, adaptive and fixed 32 respectively.

~~~powershell
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/local17b resident selected oriented16 adaptive oriented32 oriented32 adaptive oriented16 fine-reference-count local-reference-count dense-reference-count
python experiments/renderer-performance/bench_wfl_stages.py out/interiors/studio/normal.rt J:/local17c resident selected leaf4096 oriented32 adaptive oriented16 oriented16 adaptive oriented32 leaf4096 selected --calibrate
clang++ -std=c++17 -O2 -Iinclude experiments/renderer-performance/check_fiber_frames.cpp -o frame_test.exe
$env:RT_FIBER_FOREST='adaptive'
./frame_test.exe
~~~

[Launch measurements](measurements/local17.csv) include the initial policy (A), final policy (B) and calibration (C). Histogram columns give leaf counts at 8, 16 and 32. [B diagnostic counters](measurements/local17-counts.csv). C++ synthetic fixtures independently vary density and dispersion, check equal scores, ID permutation and projected endpoint bounds. Python profile checks exercise rejection after an image mismatch.

## Results

B, mean of two launch medians in mirrored order, maximum sampled peak across the pair. All layouts preserved final linear RGB exactly within each API. Neither sample settings nor shadow query counts changed (DXR 152236584, Vulkan 152232392).

| API | directions | BLAS | shadow candidates | ms | peak MiB |
|---|---|---:|---:|---:|---:|
| DXR |16|208|205553243|118.90|1017.91|
| DXR |local|344|150613820|112.70|1021.49|
| DXR |32|416|118707549|107.69|1023.30|
| Vulkan |16|208|211365660|130.34|1433.94|
| Vulkan |local|344|154795355|123.49|1444.42|
| Vulkan |32|416|123015022|118.09|1513.51|

One leaf chose 8, three chose 16, nine chose 32 on both APIs. DXR local in B crossed the load stability threshold twice, so these times are descriptive only. The two Vulkan fixed-32 launches peaked at 1513.51 and 1448.94 MiB. This variation precludes attributing the entire peak difference to BLAS size. Startup and CPU clustering time were not benchmarked. No new relevant issue or sub-study at the check boundaries (#138, sub #22).

C reversed the order. DXR means 113.58 / 107.74 / 101.06 ms and Vulkan 130.69 / 117.19 / 113.44 ms (16 / local / 32). Final RGB errors remained zero. DXR had one transition each for 16 and 32, leaving only adaptive with two qualified wins over the spatial baseline. Vulkan selected oriented32. These are local profile outcomes, not global defaults. The fastest raw mean need not meet the stability gate.
