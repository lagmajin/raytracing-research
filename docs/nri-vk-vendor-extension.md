# NRI Vulkan vendor extension probe

`rt_nri_vk_ser_probe` is a Vulkan-only, opt-in experiment for NVIDIA shader execution reordering (SER). It queries `VK_NV_ray_tracing_invocation_reorder` and its feature bit on the Vulkan physical device. The default invocation only reports support. `--enable-ser` creates a Vulkan device with the extension and its feature explicitly enabled, then wraps that native device with NRI v192. `--dispatch` runs two small ray-generation shaders, one ordinary and one containing the SER instruction, then compares their per-invocation output. The tool does not select or initialize D3D12.

```powershell
cmake -S . -B build-nri-probe -DRT_ENABLE_NRI_PROBE=ON
cmake --build build-nri-probe --config Release --target rt_nri_vk_ser_probe
build-nri-probe/Release/rt_nri_vk_ser_probe.exe
build-nri-probe/Release/rt_nri_vk_ser_probe.exe --enable-ser
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -S rgen shaders/nri_ser_baseline.rgen -o build-nri-probe/Release/ser-baseline.spv
& "$env:VULKAN_SDK/Bin/glslangValidator.exe" -V --target-env vulkan1.2 -S rgen shaders/nri_ser_reorder.rgen -o build-nri-probe/Release/ser-reorder.spv
build-nri-probe/Release/rt_nri_vk_ser_probe.exe --dispatch build-nri-probe/Release/ser-baseline.spv build-nri-probe/Release/ser-reorder.spv
```

The extension is not a general switch that automatically reorders every ray. A ray tracing shader must use the `SPV_NV_shader_invocation_reorder` instruction and provide a hint or hit object. The two source shaders write `index * 13 + 7` into a 64-entry storage buffer; the SER shader requests grouping hints from the launch index. The dispatch path creates a minimal ray-generation-only pipeline, so it needs no acceleration structure, miss shader, scene, or lighting. It compares the complete baseline and SER buffers for exact equality. This validates shader compilation, explicit feature enablement, dispatch, and output parity. It does not measure whether the driver reordered lanes or improve rendering performance. The Vulkan reference describes SER as explicit shader-controlled reordering for locality and lists `VK_KHR_ray_tracing_pipeline` as a dependency: [VK_NV_ray_tracing_invocation_reorder](https://docs.vulkan.org/refpages/latest/refpages/source/VK_NV_ray_tracing_invocation_reorder.html).

## NRI boundary

NRI v192's `DeviceCreationDesc::vkExtensions` accepts additional instance and device extension names. Its device-creation feature chain handles NRI's known Vulkan features, but has no field for `VkPhysicalDeviceRayTracingInvocationReorderFeaturesNV`. The probe therefore creates a Vulkan device with that feature struct on the native `VkDeviceCreateInfo::pNext` chain and calls `nriCreateDeviceFromVKDevice`. This keeps the custom extension setup in the opt-in Vulkan experiment and leaves the existing D3D12 path alone.

## Local capability inventory

On Windows x64 with Vulkan SDK 1.4.341.1 and the Vulkan loader reporting instance version 1.4.357, `vulkaninfo` identified an NVIDIA GeForce RTX 4070 Ti (vendor `0x10de`, device `0x2782`) on driver 621.47. The device reported Vulkan 1.4.357 and `VK_NV_ray_tracing_invocation_reorder`; the queried SER feature bit was true. The extension names below were printed by `vulkaninfo` on that device. This is a local capability inventory, not a claim that each extension is useful, enabled, or used by NRI.

The capability run reported `extension=available feature=available queue=available`. With `--enable-ser`, Vulkan device creation succeeded and NRI v192 wrapped the same device. The two shaders compiled with Vulkan SDK glslang 16.2.0; `spirv-dis` confirmed that only the SER module contains `OpReorderThreadWithHintNV`. On RTX 4070 Ti, `--dispatch` completed both 64-invocation ray-generation dispatches and reported `exact_matches=64 checksum=26656 result=pass`. This is a correctness smoke test, not a performance measurement or a full renderer test.

```text
VK_NV_acquire_winrt_display
VK_NV_clip_space_w_scaling
VK_NV_cluster_acceleration_structure
VK_NV_compute_occupancy_priority
VK_NV_compute_shader_derivatives
VK_NV_cooperative_matrix
VK_NV_cooperative_matrix_decode_vector
VK_NV_cooperative_matrix2
VK_NV_cooperative_vector
VK_NV_copy_memory_indirect
VK_NV_corner_sampled_image
VK_NV_coverage_reduction_mode
VK_NV_cuda_kernel_launch
VK_NV_dedicated_allocation
VK_NV_dedicated_allocation_image_aliasing
VK_NV_descriptor_pool_overallocation
VK_NV_device_diagnostic_checkpoints
VK_NV_device_diagnostics_config
VK_NV_device_generated_commands
VK_NV_device_generated_commands_compute
VK_NV_disk_cache_utils
VK_NV_external_compute_queue
VK_NV_external_memory
VK_NV_external_memory_capabilities
VK_NV_external_memory_win32
VK_NV_fill_rectangle
VK_NV_fragment_coverage_to_color
VK_NV_fragment_shader_barycentric
VK_NV_fragment_shading_rate_enums
VK_NV_framebuffer_mixed_samples
VK_NV_geometry_shader_passthrough
VK_NV_inherited_viewport_scissor
VK_NV_internal_handle
VK_NV_internal_nvpresent
VK_NV_linear_color_attachment
VK_NV_low_latency
VK_NV_low_latency2
VK_NV_memory_decompression
VK_NV_mesh_shader
VK_NV_optical_flow
VK_NV_partitioned_acceleration_structure
VK_NV_present_metering
VK_NV_push_constant_bank
VK_NV_raw_access_chains
VK_NV_ray_tracing
VK_NV_ray_tracing_invocation_reorder
VK_NV_ray_tracing_motion_blur
VK_NV_representative_fragment_test
VK_NV_sample_mask_override_coverage
VK_NV_scissor_exclusive
VK_NV_shader_atomic_float16_vector
VK_NV_shader_image_footprint
VK_NV_shader_sm_builtins
VK_NV_shader_subgroup_partitioned
VK_NV_shading_rate_image
VK_NV_viewport_array2
VK_NV_viewport_swizzle
VK_NV_win32_keyed_mutex
```

The `VK_EXT_ray_tracing_invocation_reorder` promotion was also advertised by this driver. This experiment uses the NVIDIA extension name because the goal is to test the vendor-specific path directly.
