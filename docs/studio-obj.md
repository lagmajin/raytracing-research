# OBJ memory policy in Ray Studio

The shared launch path in tools/render.py serves both the standard renderer and apps/ray_studio/resident.py. Auto selects balanced batches and reusable per-worker PMR scratch on CPU and DXR, and fast loading on Vulkan. Existing shadow experiments and path studies preserve their controls. Explicit --obj-memory original retains profile-specific preparation. Use batch for fast loading or arena for balanced PMR loading. These settings affect compatible OBJ jobs only. Identity-transformed unnamed meshes can be published in source order. No scene-name dispatch. See [the earlier allocator comparison](startup-alloc.md).

RT_CPP_ALLOCATOR also applies to the CPU rt_render executable in MSVC x64 builds. The distributed default remains the standard C++ allocator. A replacement targets executable C++ allocation and is separate from the OBJ policy. It does not switch GPU heap allocation or all DLL allocations.

## Reproduction

Same machine and standard static inputs as [the parallel BVH tests](main-parallel.md). CPU uses parallel construction in both arms. For 1920x1080 depth 3, CPU 1 spp with 12 workers and GPUs 2 spp, run from the repository root after building the same Release targets and auxiliary shaders.

    python experiments/renderer-performance/bench_studio_obj.py out/interiors/kitchen/kitchen.rt out/classroom/room.rt out/interiors/studio/normal.rt
    $env:OBJ_RESIDENT='1'
    python experiments/renderer-performance/bench_studio_obj.py out/interiors/kitchen/kitchen.rt

The loader comparison runs the original policy, auto twice and original again. These are two starts per arm, with warm filesystem caches possible. Each cell gives original / auto means. Wall is process launch through PFM export and exit. Host memory is the observed process peak. Single time uses CPU render_ms, DXR gpu_dispatch_ms or Vulkan workload_ms. Resident time uses the median of five GPU intervals after one warmup in a static six-frame submission. These intervals exclude setup and final readback. Single and resident timings have different scopes. The GUI launcher is tested separately for environment selection. This benchmark does not time Tk or presentation.

[Individual runs](measurements/studio-obj.csv)

| Run | Scene | API | Wall s | Wall reduction | Render ms | RAM MiB |
|---|---|---|---|---|---|---|
| single | kitchen | cpu | 7.896 / 7.677 | 2.8% | 6423.29 / 6598.90 | 799.2 / 876.9 |
| single | kitchen | dxr | 2.131 / 1.698 | 20.3% | 21.22 / 21.64 | 1775.0 / 1775.0 |
| single | kitchen | vulkan | 8.574 / 7.194 | 16.1% | 187.76 / 160.96 | 3023.1 / 3027.5 |
| single | room | cpu | 12.135 / 10.599 | 12.7% | 9274.56 / 9282.53 | 210.0 / 210.0 |
| single | room | dxr | 3.159 / 1.619 | 48.7% | 24.24 / 22.37 | 549.5 / 549.9 |
| single | room | vulkan | 6.874 / 4.800 | 30.2% | 74.02 / 68.38 | 1215.2 / 1215.3 |
| single | normal | cpu | 7.396 / 6.490 | 12.2% | 3039.51 / 2689.12 | 3436.6 / 3425.6 |
| single | normal | dxr | 5.323 / 5.208 | 2.2% | 21.66 / 20.58 | 4585.5 / 4587.3 |
| single | normal | vulkan | 18.649 / 16.181 | 13.2% | 329.61 / 313.69 | 8011.2 / 8019.2 |
| resident | kitchen | dxr | 2.533 / 1.986 | 21.6% | 26.69 / 21.07 | 1774.4 / 1774.8 |
| resident | kitchen | vulkan | 8.332 / 6.906 | 17.1% | 82.89 / 44.20 | 3027.0 / 3027.7 |

All 44 final PFM comparisons had zero maximum error. Keep auto for wall time, with original available for memory-constrained runs. Kitchen CPU peak rose by 77.7 MiB for a small wall gain. The resident Vulkan original medians were 121.694 and 44.0882 ms, so the second matched auto closely. DXR resident medians improved but single dispatch did not. Two starts per arm without clock or contention controls cannot establish a GPU throughput gain. This tests the loading bundle, not allocator substitution in isolation. Standard, mimalloc, jemalloc and snmalloc CPU builds produced identical softbox_blocks PFM hashes in a separate smoke test.
