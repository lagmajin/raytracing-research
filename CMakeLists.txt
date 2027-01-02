cmake_minimum_required(VERSION 3.20)
project(raytracing_research LANGUAGES CXX)

set(RT_RECEIVER_GUIDE "0" CACHE STRING "Studio proposals: 0 off, 1 position, 2 shared history, 3 also glossy")
if(NOT RT_RECEIVER_GUIDE MATCHES "^[0-3]$")
  message(FATAL_ERROR "RT_RECEIVER_GUIDE must be 0, 1, 2 or 3")
endif()
option(RT_TERMINAL_EMISSION "Reserve final Studio vertex for emitter hits (increase depth by one)" OFF)
set(RT_TERMINAL_SELECT "AUTO" CACHE STRING "Terminal ray roulette: AUTO, 0 full, 1 wide proxy, 2 tight proxy")
option(RT_TERMINAL_AUDIT "Write ray counts instead of beauty (Studio research captures only)" OFF)
if(NOT RT_TERMINAL_SELECT MATCHES "^(AUTO|[0-2])$")
  message(FATAL_ERROR "RT_TERMINAL_SELECT must be AUTO, 0, 1 or 2")
endif()
if((RT_TERMINAL_SELECT MATCHES "^[12]$" OR RT_TERMINAL_AUDIT) AND NOT RT_TERMINAL_EMISSION)
  message(FATAL_ERROR "Terminal experiments require RT_TERMINAL_EMISSION=ON")
endif()
set(studio_guide_args "")
option(RT_STUDIO_MESH_NEE "Pair emissive triangle NEE with diffuse continuation on one in four samples" OFF)
if(RT_STUDIO_MESH_NEE)
  list(APPEND studio_guide_args -DWF_MESH_NEE=1)
endif()
option(RT_STUDIO_EMISSION_AUDIT "Use light-layer alpha 6..9 for mesh emission by last event instead of sun" OFF)
if(RT_STUDIO_EMISSION_AUDIT)
  list(APPEND studio_guide_args -DWF_EMISSION_AUDIT=1)
endif()
option(RT_STUDIO_PRIMARY_PORTAL "Concentrate masked portal proposals on the first camera bounce" OFF)
if(RT_STUDIO_PRIMARY_PORTAL)
  list(APPEND studio_guide_args -DWF_PRIMARY_PORTAL=1)
endif()
option(RT_STUDIO_SUN_NEE_ONLY "Remove the optional companion BSDF solar-disk connection and its MIS weight" OFF)
if(RT_STUDIO_SUN_NEE_ONLY)
  list(APPEND studio_guide_args -DWF_SUN_NEE_ONLY=1)
endif()
option(RT_STUDIO_TRANSMISSION "Read Studio transmission image atlases" OFF)
option(RT_STUDIO_CORRELATED_OPAQUE "Use height-correlated Smith masking for Studio GGX" OFF)
option(RT_STUDIO_DIRECTIONAL_ALBEDO "Experiment with integrated GGX base attenuation" OFF)
option(RT_STUDIO_LOBE_IMPORTANCE "Reprice Studio dielectric continuation by base reflectance" OFF)
option(RT_STUDIO_SOLID_RECT "Sample large Studio rectangles in solid angle" OFF)
if(RT_STUDIO_SOLID_RECT)
  list(APPEND studio_guide_args -DWF_SOLID_RECT=1)
endif()
if(RT_STUDIO_DIRECTIONAL_ALBEDO)
  set(RT_STUDIO_CORRELATED_OPAQUE ON)
  list(APPEND studio_guide_args -DWF_DIRECTIONAL_ALBEDO=1)
endif()
if(RT_STUDIO_CORRELATED_OPAQUE)
  list(APPEND studio_guide_args -DWF_CORRELATED_OPAQUE=1)
endif()
if(RT_STUDIO_LOBE_IMPORTANCE)
  list(APPEND studio_guide_args -DWF_LOBE_IMPORTANCE=1)
endif()
if(RT_STUDIO_TRANSMISSION)
  list(APPEND studio_guide_args -DWF_STUDIO_TRANSMISSION=1)
endif()
option(RT_STUDIO_CYCLES_GLASS "Use correlated Smith and Cycles transmission weighting in Studio" OFF)
if(RT_STUDIO_CYCLES_GLASS)
  list(APPEND studio_guide_args -DWF_CYCLES_GLASS=1)
endif()
option(RT_STUDIO_GLASS_NEE "Experimental biased four-candidate rough glass light sampling" OFF)
option(RT_STUDIO_GLASS_MIS "Pair rough glass lamp proposals with the sampled BSDF direction" OFF)
option(RT_STUDIO_GLASS_BVH "Cull analytic lamp tests using the Studio light hierarchy" OFF)
option(RT_STUDIO_GLASS_TINT "Use Principled transmission tint at each mapped glass interface" OFF)
option(RT_STUDIO_GLASS_PATH_TYPE "Distinguish delta reflections from refraction in Light Path bypass" ON)
option(RT_STUDIO_GLASS_DISK "Sample receiver-facing point disks uniformly in area for glass MIS" OFF)
if(RT_STUDIO_GLASS_BVH OR RT_STUDIO_GLASS_DISK)
  set(RT_STUDIO_GLASS_MIS ON)
endif()
if(RT_STUDIO_GLASS_BVH)
  list(APPEND studio_guide_args -DWF_GLASS_BVH=1)
endif()
if(RT_STUDIO_GLASS_TINT)
  list(APPEND studio_guide_args -DWF_GLASS_TINT=1)
endif()
if(RT_STUDIO_GLASS_DISK)
  list(APPEND studio_guide_args -DWF_GLASS_DISK=1)
endif()
if(RT_STUDIO_GLASS_MIS)
  set(RT_STUDIO_GLASS_NEE ON)
  list(APPEND studio_guide_args -DWF_GLASS_MIS=1)
endif()
if(RT_STUDIO_GLASS_NEE)
  if(NOT RT_STUDIO_CYCLES_GLASS)
    message(FATAL_ERROR "RT_STUDIO_GLASS_NEE requires RT_STUDIO_CYCLES_GLASS")
  endif()
  list(APPEND studio_guide_args -DWF_GLASS_NEE=1)
endif()
option(RT_STUDIO_REFLECTION_BYPASS "Honor Blender reflection-transparent mapped glass on Studio secondary rays" OFF)
if(RT_STUDIO_REFLECTION_BYPASS)
  if(RT_STUDIO_EMISSION_AUDIT AND NOT RT_STUDIO_GLASS_PATH_TYPE)
    message(FATAL_ERROR "Emission audit with reflection bypass requires RT_STUDIO_GLASS_PATH_TYPE")
  endif()
  list(APPEND studio_guide_args -DWF_REFLECT_CLEAR=1)
  if(RT_STUDIO_GLASS_PATH_TYPE)
    list(APPEND studio_guide_args -DWF_GLASS_PATH_TYPE=1)
  endif()
endif()
foreach(api IN ITEMS DXR VULKAN)
  set(RT_${api}_SHADE_STUDY "OFF" CACHE STRING "Studio quality glass shading experiment")
  set(shade_${api} "")
  set(study_mode "${RT_${api}_SHADE_STUDY}")
  if(study_mode MATCHES "^(SPECIAL|BOUND|SHARE|SPECIAL_BOUND|NOEYE|PICK|UNIFORM|CDF|PICK_CDF|NEIGHBOR)$")
    string(REPLACE "_" ";" study_flags "${study_mode}")
    foreach(flag IN LISTS study_flags)
      list(APPEND shade_${api} -DWF_TEST_${flag}=1)
    endforeach()
    if(study_mode MATCHES "^(NOEYE|PICK|UNIFORM|PICK_CDF)$")
      message(WARNING "${api} diagnostic shading enabled. Do not use these images for quality comparisons.")
    endif()
  elseif(NOT study_mode STREQUAL "OFF")
    message(FATAL_ERROR "Invalid ${api} shading experiment: ${study_mode}")
  endif()
  set(RT_${api}_SUFFIX_COST "" CACHE STRING "Measured suffix shares in thousandths from suffix_profile.py")
  set(suffix_${api} "")
  if(NOT "${RT_${api}_SUFFIX_COST}" STREQUAL "")
    if(NOT "${RT_${api}_SUFFIX_COST}" MATCHES "^([1-9][0-9]*),([1-9][0-9]*)$")
      message(FATAL_ERROR "Invalid ${api} suffix cost pair")
    endif()
    if(CMAKE_MATCH_1 GREATER 1000 OR CMAKE_MATCH_2 GREATER CMAKE_MATCH_1)
      message(FATAL_ERROR "${api} suffix shares must be non-increasing and <= 1000")
    endif()
    list(APPEND suffix_${api} -DWF_COST0=${CMAKE_MATCH_1} -DWF_COST1=${CMAKE_MATCH_2})
  endif()
endforeach()
if(RT_RECEIVER_GUIDE)
  list(APPEND studio_guide_args -DWF_RECEIVER_GUIDE=${RT_RECEIVER_GUIDE})
endif()
if(RT_TERMINAL_EMISSION)
  list(APPEND studio_guide_args -DWF_TERMINAL_EMISSION=1)
endif()
if(RT_TERMINAL_SELECT MATCHES "^[12]$")
  list(APPEND studio_guide_args -DWF_TERMINAL_SELECT=${RT_TERMINAL_SELECT})
endif()
if(RT_TERMINAL_AUDIT)
  list(APPEND studio_guide_args -DWF_TERMINAL_AUDIT=1)
endif()
find_package(Threads REQUIRED)
include(cmake/MaterialInterop.cmake)
option(RT_BVH_DENSE_NODES "Use 240-byte CPU BVH8 nodes instead of 256-byte nodes" OFF)
if(RT_BVH_DENSE_NODES)
  add_compile_definitions(RT_BVH_DENSE_NODES=1)
endif()
option(RT_TBB_ALLOCATOR "Experimental Windows oneTBB allocator for GPU renderers" OFF)
set(RT_CPP_ALLOCATOR "default" CACHE STRING "C++ allocator for renderer executables")
set_property(CACHE RT_CPP_ALLOCATOR PROPERTY STRINGS default mimalloc jemalloc snmalloc)
function(enable_gpu_allocator target)
  if(NOT RT_CPP_ALLOCATOR STREQUAL "default")
    if(RT_TBB_ALLOCATOR OR NOT MSVC OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
      message(FATAL_ERROR "Use one C++ allocator at a time on MSVC x64")
    endif()
    if(NOT TARGET rt_allocator_override)
      add_library(rt_allocator_override OBJECT src/renderer_allocator.cpp)
      target_compile_features(rt_allocator_override PRIVATE cxx_std_20)
      if(RT_CPP_ALLOCATOR STREQUAL "mimalloc")
        find_package(mimalloc CONFIG REQUIRED)
        target_compile_definitions(rt_allocator_override PRIVATE RT_ALLOC_MI)
        target_link_libraries(rt_allocator_override PUBLIC mimalloc)
      elseif(RT_CPP_ALLOCATOR STREQUAL "snmalloc")
        find_package(snmalloc CONFIG REQUIRED)
        target_compile_definitions(rt_allocator_override PRIVATE RT_ALLOC_SN)
        target_link_libraries(rt_allocator_override PUBLIC snmalloc::snmalloc)
      elseif(RT_CPP_ALLOCATOR STREQUAL "jemalloc")
        find_path(RT_JEMALLOC_INCLUDE jemalloc/jemalloc.h REQUIRED)
        find_library(RT_JEMALLOC_LIB NAMES jemalloc REQUIRED)
        target_compile_definitions(rt_allocator_override PRIVATE RT_ALLOC_JE)
        target_include_directories(rt_allocator_override PRIVATE "${RT_JEMALLOC_INCLUDE}")
        target_link_libraries(rt_allocator_override PUBLIC "${RT_JEMALLOC_LIB}")
      else()
        message(FATAL_ERROR "Unsupported RT_CPP_ALLOCATOR")
      endif()
    endif()
    target_link_libraries(${target} PRIVATE rt_allocator_override)
  elseif(RT_TBB_ALLOCATOR)
    if(NOT MSVC)
      message(FATAL_ERROR "RT_TBB_ALLOCATOR requires MSVC and the shared CRT")
    endif()
    find_package(TBB CONFIG REQUIRED COMPONENTS tbbmalloc tbbmalloc_proxy)
    target_sources(${target} PRIVATE src/tbb_allocator.cpp)
    target_link_libraries(${target} PRIVATE TBB::tbbmalloc_proxy TBB::tbbmalloc)
    add_custom_command(TARGET ${target} POST_BUILD COMMAND "${CMAKE_COMMAND}" -E copy_if_different
      "$<TARGET_FILE:TBB::tbbmalloc>" "$<TARGET_FILE:TBB::tbbmalloc_proxy>" "$<TARGET_FILE_DIR:${target}>" VERBATIM)
  endif()
endfunction()
option(RT_TBB_READBACK "Use oneTBB for DXR accumulation and DXR/Vulkan AOV processing" OFF)
function(enable_parallel_readback target)
  if(RT_TBB_READBACK)
    find_package(TBB CONFIG REQUIRED COMPONENTS tbb)
    target_link_libraries(${target} PRIVATE TBB::tbb)
    target_compile_definitions(${target} PRIVATE RT_PARALLEL_READBACK=1)
    if(WIN32)
      add_custom_command(TARGET ${target} POST_BUILD COMMAND "${CMAKE_COMMAND}" -E copy_if_different
        "$<TARGET_FILE:TBB::tbb>" "$<TARGET_FILE_DIR:${target}>" VERBATIM)
    endif()
  endif()
endfunction()
set(CMAKE_CXX_STANDARD 17)
add_executable(rt_transport_budget EXCLUDE_FROM_ALL tools/transport_budget.cpp)
target_include_directories(rt_transport_budget PRIVATE include)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
add_library(rtcore src/rt.cpp src/cpu_primary.cpp src/bvh_build.cpp src/bvh_pack.cpp src/bvh_refit.cpp src/bvh_traversal.cpp src/bvh_single.cpp src/spectral.cpp src/texture_io.cpp src/medium_grid.cpp src/bvh8.cpp src/sobol_packet.cpp)
if(CMAKE_SYSTEM_PROCESSOR MATCHES "^(AMD64|amd64|x86_64|X86_64)$")
  if(MSVC)
    if(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
      set_source_files_properties(src/bvh8.cpp src/bvh_single.cpp PROPERTIES COMPILE_OPTIONS "/arch:AVX2;/clang:-ffp-contract=off")
    else()
      set_source_files_properties(src/bvh8.cpp src/bvh_single.cpp PROPERTIES COMPILE_OPTIONS "/arch:AVX2")
    endif()
  else()
    set_source_files_properties(src/bvh8.cpp src/bvh_single.cpp PROPERTIES COMPILE_OPTIONS "-mavx2;-ffp-contract=off")
  endif()
  if(MSVC)
    set_source_files_properties(src/sobol_packet.cpp PROPERTIES COMPILE_OPTIONS "/arch:AVX2")
  else()
    set_source_files_properties(src/sobol_packet.cpp PROPERTIES COMPILE_OPTIONS "-mavx2")
  endif()
endif()
target_include_directories(rtcore PUBLIC include)
if(MSVC)
  target_compile_options(rtcore PRIVATE /W4 /fp:precise)
else()
  target_compile_options(rtcore PRIVATE -Wall -Wextra -Wpedantic)
endif()
add_executable(rt_render src/main.cpp)
target_link_libraries(rt_render PRIVATE rtcore Threads::Threads)
if(NOT RT_CPP_ALLOCATOR STREQUAL "default")
  enable_gpu_allocator(rt_render)
endif()
set(RT_CPU_PGO "off" CACHE STRING "MSVC rt_render Release profile stage")
set_property(CACHE RT_CPU_PGO PROPERTY STRINGS off ltcg train use)
if(NOT RT_CPU_PGO STREQUAL "off")
  if(NOT CMAKE_CXX_COMPILER_ID STREQUAL "MSVC" OR NOT RT_CPU_PGO MATCHES "^(ltcg|train|use)$")
    message(FATAL_ERROR "RT_CPU_PGO requires MSVC and ltcg, train or use")
  endif()
  set_target_properties(rtcore rt_render PROPERTIES INTERPROCEDURAL_OPTIMIZATION_RELEASE TRUE)
  if(RT_CPU_PGO STREQUAL "train")
    target_link_options(rt_render PRIVATE "$<$<CONFIG:Release>:/GENPROFILE>")
  elseif(RT_CPU_PGO STREQUAL "use")
    target_link_options(rt_render PRIVATE "$<$<CONFIG:Release>:/USEPROFILE>")
  endif()
endif()
add_executable(rt_lux tools/desk_lux.cpp)
target_link_libraries(rt_lux PRIVATE rtcore)
add_executable(rt_light_mix tools/light_mix_render.cpp)
target_link_libraries(rt_light_mix PRIVATE rtcore)
add_executable(rt_aov tools/rt_aov.cpp)
target_link_libraries(rt_aov PRIVATE rtcore)
add_executable(rt_beam_scene_probe tools/beam_scene_probe.cpp)
target_link_libraries(rt_beam_scene_probe PRIVATE rtcore)
add_executable(rt_scene_transport_matrix tools/scene_transport_matrix.cpp)
target_link_libraries(rt_scene_transport_matrix PRIVATE rtcore)
option(RT_ENABLE_NRI_PROBE "Fetch and build the optional NRI API/device capability probe" OFF)
if(RT_ENABLE_NRI_PROBE)
  option(RT_NRI_ENABLE_D3D12 "Build the optional NRI probe with its D3D12 backend" ${WIN32})
  if(CMAKE_VERSION VERSION_LESS 3.30)
    message(FATAL_ERROR "RT_ENABLE_NRI_PROBE requires CMake 3.30 or newer; the default project still supports CMake 3.20")
  endif()
  if(WIN32 AND ((CMAKE_GENERATOR_PLATFORM AND NOT CMAKE_GENERATOR_PLATFORM MATCHES "^x64$")
      OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8
      OR CMAKE_SYSTEM_PROCESSOR MATCHES "^(ARM64|arm64|aarch64)$"))
    message(FATAL_ERROR "RT_ENABLE_NRI_PROBE currently supports x64 Windows only (NRI Agility SDK runtime deployment is x64)")
  endif()
  include(FetchContent)
  # Stable NRI v192 release (12 Nov 2026), pinned to the release commit.
  FetchContent_Declare(rt_nri
    GIT_REPOSITORY https://github.com/NVIDIA-RTX/NRI.git
    GIT_TAG cb3ab322b64ae5bfe8587154a6ef3b1459fdd415
    GIT_SHALLOW FALSE)

  # Build only the backends this small probe can select. Static NRI avoids a
  # separately deployed runtime DLL; the renderer's existing NRI/NRD targets
  # and cache inputs remain independent.
  set(NRI_STATIC_LIBRARY ON)
  set(NRI_ENABLE_D3D11_SUPPORT OFF)
  set(NRI_ENABLE_D3D12_SUPPORT ${RT_NRI_ENABLE_D3D12})
  set(NRI_ENABLE_VK_SUPPORT ON)
  set(NRI_ENABLE_WGPU_SUPPORT OFF)
  set(NRI_ENABLE_NVTX_SUPPORT OFF)
  set(NRI_ENABLE_NVAPI OFF)
  set(NRI_ENABLE_AMDAGS OFF)
  set(NRI_ENABLE_AGILITY_SDK_SUPPORT ${WIN32})
  set(NRI_ENABLE_NIS_SDK OFF)
  FetchContent_MakeAvailable(rt_nri)

  add_executable(rt_nri_probe tools/nri_probe.cpp)
  target_link_libraries(rt_nri_probe PRIVATE NRI)
  find_package(Vulkan REQUIRED)
  add_executable(rt_nri_vk_ser_probe tools/nri_vk_invocation_reorder_probe.cpp)
  target_link_libraries(rt_nri_vk_ser_probe PRIVATE NRI Vulkan::Vulkan)
  add_executable(rt_nri_vk_gbuffer_probe tools/nri_vk_gbuffer_probe.cpp)
  enable_gpu_allocator(rt_nri_vk_gbuffer_probe)
  set(RT_ROOM_OIDN "" CACHE PATH "Optional Windows OIDN SDK for Vulkan/CUDA room resolve")
  if(WIN32 AND RT_ROOM_OIDN)
    target_compile_definitions(rt_nri_vk_gbuffer_probe PRIVATE RT_ROOM_OIDN NOMINMAX WIN32_LEAN_AND_MEAN VK_USE_PLATFORM_WIN32_KHR)
    target_include_directories(rt_nri_vk_gbuffer_probe PRIVATE "${RT_ROOM_OIDN}/include")
    target_link_libraries(rt_nri_vk_gbuffer_probe PRIVATE "${RT_ROOM_OIDN}/lib/OpenImageDenoise.lib" delayimp)
    target_link_options(rt_nri_vk_gbuffer_probe PRIVATE /DELAYLOAD:OpenImageDenoise.dll)
  endif()
  enable_parallel_readback(rt_nri_vk_gbuffer_probe)
  target_link_libraries(rt_nri_vk_gbuffer_probe PRIVATE NRI Vulkan::Vulkan rtcore)
  find_program(RT_NRI_GLSLANG_VALIDATOR
    NAMES glslangValidator
    HINTS "$ENV{VULKAN_SDK}/Bin" "$ENV{VULKAN_SDK}/bin")
  if(RT_NRI_GLSLANG_VALIDATOR)
    set(RT_NRI_SHADER_OUTPUT_DIR "${CMAKE_CURRENT_BINARY_DIR}/nri-shaders")
    set(RT_NRI_GBUFFER_VERT_SPV "${RT_NRI_SHADER_OUTPUT_DIR}/nri_gbuffer.vert.spv")
    set(RT_NRI_GBUFFER_FRAG_SPV "${RT_NRI_SHADER_OUTPUT_DIR}/nri_gbuffer.frag.spv")
    set(RT_NRI_GBUFFER_SHADOW_SPV "${RT_NRI_SHADER_OUTPUT_DIR}/nri_hybrid_direct_shadow.comp.spv")
    add_custom_command(OUTPUT "${RT_NRI_GBUFFER_VERT_SPV}"
      COMMAND ${CMAKE_COMMAND} -E make_directory "${RT_NRI_SHADER_OUTPUT_DIR}"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S vert
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_gbuffer.vert" -o "${RT_NRI_GBUFFER_VERT_SPV}"
      DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_gbuffer.vert"
      VERBATIM)
    add_custom_command(OUTPUT "${RT_NRI_GBUFFER_FRAG_SPV}"
      COMMAND ${CMAKE_COMMAND} -E make_directory "${RT_NRI_SHADER_OUTPUT_DIR}"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S frag
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_gbuffer.frag" -o "${RT_NRI_GBUFFER_FRAG_SPV}"
      DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_gbuffer.frag"
      VERBATIM)
    add_custom_target(rt_projected_vk
      COMMAND ${CMAKE_COMMAND} -E make_directory "${CMAKE_CURRENT_BINARY_DIR}/cuts"
      VERBATIM)
    add_custom_command(TARGET rt_projected_vk POST_BUILD
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/room_resolve.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/resolve.spv"
      VERBATIM)
    add_custom_command(TARGET rt_projected_vk POST_BUILD
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomnodes.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomvisible.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomgrain.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomadapt.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_FIXED_SPP=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomfixed.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1 -DRT_ROOM_FIXED_SPP=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomtree.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1 -DRT_ROOM_POINT=1 -DRT_ROOM_FIXED_SPP=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roompoint.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1 -DRT_ROOM_POINT=1 -DRT_ROOM_SHELL=1 -DRT_ROOM_FIXED_SPP=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomshell.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1 -DRT_ROOM_POINT=1 -DRT_ROOM_SHELL=1 -DRT_ROOM_DAY=1 -DRT_ROOM_FIXED_SPP=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomday.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1 -DRT_ROOM_POINT=1 -DRT_ROOM_SHELL=1 -DRT_ROOM_DAY=1 -DRT_ROOM_TUNED=1 -DRT_ROOM_FIXED_SPP=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomtuned.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1 -DRT_ROOM_POINT=1 -DRT_ROOM_SHELL=1 -DRT_ROOM_DAY=1 -DRT_ROOM_DIAG=1 -DRT_ROOM_FIXED_SPP=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomdiag.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1 -DRT_ROOM_POINT=1 -DRT_ROOM_SHELL=1 -DRT_ROOM_DAY=1 -DRT_ROOM_DIAG=1 -DRT_ROOM_LOBES=1 -DRT_ROOM_FIXED_SPP=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomlobes.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1 -DRT_ROOM_POINT=1 -DRT_ROOM_SHELL=1 -DRT_ROOM_DAY=1 -DRT_ROOM_TUNED=1 -DRT_ROOM_DIAG=1 -DRT_ROOM_LOBES=1 -DRT_ROOM_FIXED_SPP=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomaudit.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roommask.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1 -DRT_ROOM_STREAM=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomstream.spv"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        -DRT_ROOM_PRUNE=1 -DNRI_COMPACT_TRIANGLE_DATA=1 -DRT_RAY_VERTEX=1
        -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1 -DRT_ROOM_NODES=1 -DRT_ROOM_VISIBLE=1 -DRT_ROOM_GRAIN=1 -DRT_ROOM_ADAPT=1 -DRT_ROOM_TREE=1 -DRT_ROOM_STREAM=1 -DRT_ROOM_SPATIAL=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomreuse.spv"
      VERBATIM)
    foreach(mode base proj bisect audit0 audit1 audit_bisect point window policy combined haar paths paths_policy livegi motiongi cachegi motionaudit cacheaudit leanmotion matched pairedmotion roomhq roomstrip roomprune roomtail roompacked roomfast roomdense roomlocal roomauto roomrapid roomtrim roomprofile roomstill castref castcert castplane)
      set(flags "")
      if(mode MATCHES "^(bisect|audit_bisect)$")
        list(APPEND flags -DRT_BISECT_CUTS=1)
      endif()
      if(mode MATCHES "^(proj|bisect|audit_bisect|audit1|point|window|combined)$")
        list(APPEND flags -DRT_PROJECTED_CUTS=1)
      endif()
      if(mode MATCHES "^audit")
        list(APPEND flags -DRT_CUT_AUDIT=1)
      endif()
      if(mode MATCHES "^(policy|combined)$")
        list(APPEND flags -DRT_TRANSPORT_POLICY=1)
      endif()
      if(mode MATCHES "^paths")
        list(APPEND flags -DRT_CUT_AUDIT=1 -DRT_PATH_AUDIT=1)
        if(mode STREQUAL "paths_policy")
          list(APPEND flags -DRT_TRANSPORT_POLICY=1)
        endif()
      endif()
      if(mode STREQUAL "pairedmotion")
        list(APPEND flags -DRT_LIVE_INDIRECT=1 -DRT_MOTION_GI=1 -DRT_LEAN_MOTION=1 -DRT_TEMPORAL_PAIR=1)
      endif()
      if(mode STREQUAL "castplane")
        list(APPEND flags -DRT_CAST_PLANE=1)
      endif()
      if(mode STREQUAL "roomstrip")
        list(APPEND flags -DRT_ROOM_STRIP=16u)
      elseif(mode MATCHES "^(roomprune|roomtail|roompacked|roomfast|roomdense|roomlocal|roomauto|roomrapid|roomtrim|roomprofile|roomstill)$")
        list(APPEND flags -DRT_ROOM_PRUNE=1)
      endif()
      if(mode MATCHES "^(roomtail|roomfast|roomlocal)$")
        list(APPEND flags -DRT_ROOM_TAIL=1)
      endif()
      if(mode MATCHES "^(roomdense|roomlocal|roomauto|roomrapid|roomtrim|roomprofile|roomstill)$")
        list(APPEND flags -DNRI_COMPACT_TRIANGLE_DATA=1)
      endif()
      if(mode STREQUAL "roomprofile")
        list(APPEND flags -DRT_ROOM_PROFILE=1 -DRT_ROOM_STRIP=8u)
      endif()
      if(mode STREQUAL "roomstill")
        list(APPEND flags -DRT_ROOM_STILL=1)
      endif()
      if(mode STREQUAL "roomtrim" OR mode STREQUAL "roomprofile" OR mode STREQUAL "roomstill")
        list(APPEND flags -DRT_TRIM_SHADOW=1)
      endif()
      if(mode MATCHES "^(roomrapid|roomtrim|roomprofile|roomstill)$")
        list(APPEND flags -DRT_RAPID=1)
      endif()
      if(mode MATCHES "^(roomauto|roomrapid|roomtrim|roomprofile|roomstill)$")
        list(APPEND flags -DRT_AUTO_BEAUTY=1)
      endif()
      if(mode STREQUAL "roomlocal")
        list(APPEND flags -DRT_LOCAL_HIT=1)
      endif()
      if(mode MATCHES "^(roompacked|roomfast|roomdense|roomlocal|roomauto|roomrapid|roomtrim|roomprofile|roomstill)$")
        list(APPEND flags -DRT_RAY_VERTEX=1)
      endif()
      if(mode MATCHES "^(roomhq|roomstrip|roomprune|roomtail|roompacked|roomfast|roomdense|roomlocal|roomauto|roomrapid|roomtrim|roomprofile|roomstill|castref|castcert|castplane)$")
        list(APPEND flags -DRT_MATCHED_CENTER=1 -DRT_ROOM_MATERIALS=1)
        if(mode MATCHES "^cast")
          list(APPEND flags -DRT_CAST=1)
        endif()
        if(mode STREQUAL "castcert")
          list(APPEND flags -DRT_CAST_CERT=1)
        endif()
      endif()
      if(mode STREQUAL "matched")
        list(APPEND flags -DRT_MATCHED_CENTER=1)
      endif()
      if(mode STREQUAL "leanmotion")
        list(APPEND flags -DRT_LIVE_INDIRECT=1 -DRT_MOTION_GI=1 -DRT_LEAN_MOTION=1)
      endif()
      if(mode MATCHES "^(cachegi|cacheaudit)$")
        list(APPEND flags -DRT_CACHE_PLANE=1)
      endif()
      if(mode MATCHES "^(motionaudit|cacheaudit)$")
        list(APPEND flags -DRT_CACHE_AUDIT=1)
      endif()
      if(mode MATCHES "^(motiongi|cachegi|motionaudit|cacheaudit)$")
        list(APPEND flags -DRT_LIVE_INDIRECT=1 -DRT_MOTION_GI=1)
      endif()
      if(mode STREQUAL "livegi")
        list(APPEND flags -DRT_LIVE_INDIRECT=1)
      endif()
      if(mode STREQUAL "haar")
        list(APPEND flags -DRT_HAAR_HISTORY=1)
      endif()
      if(mode STREQUAL "window")
        list(APPEND flags -DRT_COST_WINDOW=1)
      endif()
      if(mode STREQUAL "point")
        list(APPEND flags -DRT_POINT_ONLY=1)
      endif()
      add_custom_command(TARGET rt_projected_vk POST_BUILD
        COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp ${flags}
          "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp"
          -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/${mode}.spv" VERBATIM)
      if(mode STREQUAL "roomstill")
        add_custom_command(TARGET rt_projected_vk POST_BUILD
          COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp ${flags}
            -DRT_ROOM_STRIP=32u -DRT_ROOM_PANELS=1
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp"
            -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roompanels.spv" VERBATIM)
        add_custom_command(TARGET rt_projected_vk POST_BUILD
          COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp ${flags}
            -DRT_ROOM_STRIP=32u -DRT_ROOM_PANELS=1 -DRT_SHARED_QUERY=1
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp"
            -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomquery.spv" VERBATIM)
        add_custom_command(TARGET rt_projected_vk POST_BUILD
          COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp ${flags}
            -DRT_ROOM_STRIP=32u -DRT_ROOM_OPENINGS=1
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp"
            -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomopenings.spv" VERBATIM)
        foreach(profile openingsfast sideexit openingscount sidecount spatialroom spatialbins directionbins roomwave roomglobal roomwide roomtiles roompersist roomhits roomchunk)
          set(extra_flags "")
          if(profile MATCHES "^room(tiles|persist|hits|chunk)$")
            list(APPEND extra_flags -DRT_GPU_TILES=1)
            if(profile STREQUAL "roomchunk")
              list(APPEND extra_flags -DRT_TILE_CHUNK=1)
            endif()
            if(profile STREQUAL "roomhits")
              list(APPEND extra_flags -DRT_HIT_AUDIT=1)
            endif()
            if(profile MATCHES "^room(persist|hits)$")
              list(APPEND extra_flags -DRT_FORCE_PERSIST=1)
            endif()
          endif()
          if(profile STREQUAL "roomwide")
            list(APPEND extra_flags -DRT_ROOM_WIDE=1)
          endif()
          if(profile STREQUAL "roomglobal")
            list(APPEND extra_flags -DRT_GLOBAL_ROOM=1)
          endif()
          if(profile STREQUAL "roomwave")
            list(APPEND extra_flags -DRT_ROOM_WAVE=1)
          endif()
          if(profile MATCHES "^spatial")
            list(APPEND extra_flags -DRT_SPATIAL=1)
          endif()
          if(profile MATCHES "bins$")
            list(APPEND extra_flags -DRT_DIRECTION_BINS=1)
          endif()
          if(profile MATCHES "^side")
            list(APPEND extra_flags -DRT_SIDE_EXIT=1)
          endif()
          if(profile MATCHES "count$")
            list(APPEND extra_flags -DRT_CUT_AUDIT=1)
          endif()
          add_custom_command(TARGET rt_projected_vk POST_BUILD
            COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp ${flags}
              -DRT_ROOM_STRIP=32u -DRT_ROOM_OPENINGS=1 ${extra_flags} -DRT_SINGLE_OPENING=1 -DRT_SHARED_QUERY=1
              "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp"
              -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/${profile}.spv" VERBATIM)
        endforeach()
        add_custom_command(TARGET rt_projected_vk POST_BUILD
          COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp ${flags}
            -DRT_ROOM_STRIP=32u -DRT_ROOM_OPENINGS=1 -DRT_FIXED_PRIMARY=1
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp"
            -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomstatichit.spv" VERBATIM)
        add_custom_command(TARGET rt_projected_vk POST_BUILD
          COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp ${flags}
            -DRT_ROOM_STRIP=32u -DRT_ROOM_OPENINGS=1 -DRT_FIXED_PRIMARY=1 -DRT_FIXED_MASK=1
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp"
            -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomstaticmask.spv" VERBATIM)
        add_custom_command(TARGET rt_projected_vk POST_BUILD
          COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp ${flags}
            -DRT_ROOM_STRIP=32u -DRT_ROOM_OPENINGS=1 -DRT_FIXED_PRIMARY=1 -DRT_FIXED_MASK=1 -DRT_FIXED_BOUNCE=1
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp"
            -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/roomstaticbounce.spv" VERBATIM)
        foreach(view IN ITEMS filmtrace filmreuse stereoreuse stereomask roombeam roomconnections)
          set(view_flags -DRT_FILM_SHIFT=1 -DRT_ROOM_OPENINGS=1 -DRT_ROOM_STRIP=32u)
          if(view STREQUAL "roomconnections")
            set(view_flags -DRT_ROOM_OPENINGS=1 -DRT_ROOM_STRIP=32u -DRT_ROOM_CONNECTIONS=1)
          elseif(view STREQUAL "roombeam")
            set(view_flags -DRT_ROOM_OPENINGS=1 -DRT_ROOM_STRIP=32u -DRT_ROOM_BEAM=1)
          elseif(view MATCHES "^stereo")
            set(view_flags -DRT_ROOM_OPENINGS=1 -DRT_ROOM_STRIP=32u -DRT_FIXED_PRIMARY=1 -DRT_STEREO=1)
            if(view STREQUAL "stereomask")
              list(APPEND view_flags -DRT_FIXED_MASK=1 -DRT_FIXED_BOUNCE=1)
            endif()
          elseif(view STREQUAL "filmreuse")
            list(APPEND view_flags -DRT_FIXED_PRIMARY=1)
          endif()
          add_custom_command(TARGET rt_projected_vk POST_BUILD
            COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp ${flags} ${view_flags}
              "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp"
              -o "${CMAKE_CURRENT_BINARY_DIR}/cuts/${view}.spv" VERBATIM)
        endforeach()
      endif()
    endforeach()
    add_custom_command(OUTPUT "${RT_NRI_GBUFFER_SHADOW_SPV}"
      COMMAND ${CMAKE_COMMAND} -E make_directory "${RT_NRI_SHADER_OUTPUT_DIR}"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${RT_NRI_GBUFFER_SHADOW_SPV}"
      DEPENDS include/live_history.inc "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc
      VERBATIM)
    set(RT_NRI_COMPACT_SPV "${RT_NRI_SHADER_OUTPUT_DIR}/nri_hybrid_direct_shadow.compact.spv")
    add_custom_command(OUTPUT "${RT_NRI_COMPACT_SPV}"
      COMMAND ${CMAKE_COMMAND} -E make_directory "${RT_NRI_SHADER_OUTPUT_DIR}"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp -DNRI_COMPACT_TRIANGLE_DATA=1
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${RT_NRI_COMPACT_SPV}"
      DEPENDS include/live_history.inc "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc
      VERBATIM)
    option(RT_BUILD_MATERIAL_SER "Compile hardware SER ray generation shaders" OFF)
    foreach(wave_variant IN ITEMS ray32 virtual32 qualityvirtual32 qualityglass32 qualitycounts32 qualitycounts hot vector fullhot fullvector segment cost fullsegment fullcost base research roulette subgroup ballot partition clas sm glass ntc ntcglass quality qualityglass lightlayers albedoguide junkshop)
    set(wave_spv "${RT_NRI_GBUFFER_SHADOW_SPV}.wave")
    set(research_args "")
    if(wave_variant STREQUAL "qualityvirtual32")
      set(research_args -DRT_RAY_VERTEX=1 -DWF_RGB8=1 -DWF_CLEAR_SHADOW=1 -DRT_VIRTUAL_ATLAS=1)
      string(APPEND wave_spv ".qualityglass.ray32.vt")
    elseif(wave_variant STREQUAL "virtual32")
      set(research_args -DRT_RAY_VERTEX=1 -DRT_VIRTUAL_ATLAS=1)
      string(APPEND wave_spv ".ray32.vt")
    elseif(wave_variant MATCHES "^qualitycounts")
      string(APPEND wave_spv ".qualityglass.counts")
      set(research_args -DWF_RGB8=1 -DWF_CLEAR_SHADOW=1 -DWF_RESEARCH=1)
      if(wave_variant STREQUAL "qualitycounts32")
        string(APPEND wave_spv ".ray32")
        list(APPEND research_args -DRT_RAY_VERTEX=1)
      endif()
    elseif(wave_variant STREQUAL "ray32" OR wave_variant STREQUAL "qualityglass32")
      set(research_args -DRT_RAY_VERTEX=1)
      if(wave_variant STREQUAL "qualityglass32")
        list(APPEND research_args -DWF_RGB8=1 -DWF_CLEAR_SHADOW=1)
        string(APPEND wave_spv ".qualityglass")
      endif()
      string(APPEND wave_spv ".ray32")
    elseif(wave_variant MATCHES "^(full)?(segment|cost|hot|vector)$")
      string(APPEND wave_spv ".${wave_variant}")
      if(wave_variant MATCHES "hot|vector")
        list(APPEND research_args -DWF_HOT_BIN=1)
        if(wave_variant MATCHES "vector")
          list(APPEND research_args -DWF_VECTOR_BIN=1)
        endif()
      else()
        list(APPEND research_args -DWF_SEGMENT_COST=1)
      endif()
      if(wave_variant MATCHES "cost$")
        list(APPEND research_args -DWF_SUFFIX_COST=1)
      endif()
      if(wave_variant MATCHES "^full")
        list(APPEND research_args -DWF_RGB8=1 -DWF_CLEAR_SHADOW=1)
      endif()
    elseif(wave_variant STREQUAL "subgroup" OR wave_variant STREQUAL "ballot" OR wave_variant STREQUAL "partition")
      string(APPEND wave_spv ".${wave_variant}")
      set(research_args -DWF_SUBGROUP=1)
      if(wave_variant STREQUAL "ballot")
        list(APPEND research_args -DWF_PAIR_BALLOT=1)
      elseif(wave_variant STREQUAL "partition")
        list(APPEND research_args -DWF_PARTITION=1)
      endif()
    elseif(wave_variant STREQUAL "sm")
      string(APPEND wave_spv ".sm")
      set(research_args -DWF_SM=1)
    elseif(wave_variant STREQUAL "clas")
      string(APPEND wave_spv ".clas")
      set(research_args -DWF_CLAS=1)
    elseif(wave_variant STREQUAL "lightlayers")
      string(APPEND wave_spv ".lightlayers")
      set(research_args -DWF_RGB8=1 -DWF_CLEAR_SHADOW=1 -DWF_LIGHT_LAYERS=1)
    elseif(wave_variant STREQUAL "albedoguide")
      string(APPEND wave_spv ".albedoguide")
      set(research_args -DWF_RGB8=1 -DWF_CLEAR_SHADOW=1 -DWF_ALBEDO_GUIDE=1)
    elseif(wave_variant STREQUAL "junkshop")
      string(APPEND wave_spv ".junkshop")
      set(research_args -DWF_RGB8=1 -DWF_CLEAR_SHADOW=1 -DWF_JUNKSHOP=1)
    elseif(wave_variant MATCHES "^quality")
      string(APPEND wave_spv ".${wave_variant}")
      set(research_args -DWF_RGB8=1)
      if(wave_variant STREQUAL "qualityglass")
        list(APPEND research_args -DWF_CLEAR_SHADOW=1)
      endif()
    elseif(wave_variant MATCHES "^ntc")
      string(APPEND wave_spv ".${wave_variant}")
      set(research_args -DWF_NTC=1)
      if(wave_variant STREQUAL "ntcglass")
        list(APPEND research_args -DWF_CLEAR_SHADOW=1)
      endif()
    elseif(wave_variant STREQUAL "glass")
      string(APPEND wave_spv ".glass")
      set(research_args -DWF_CLEAR_SHADOW=1)
    elseif(wave_variant STREQUAL "research")
      string(APPEND wave_spv ".research")
      set(research_args -DWF_RESEARCH=1)
    elseif(wave_variant STREQUAL "roulette")
      string(APPEND wave_spv ".roulette")
      set(research_args -DWF_ROULETTE=1)
    endif()
    if(wave_variant MATCHES "^qualityglass(32)?$")
      list(APPEND research_args ${shade_VULKAN})
    endif()
    if(wave_variant MATCHES "^(qualityglass(32)?|lightlayers)$")
      list(APPEND research_args ${studio_guide_args} ${suffix_VULKAN})
      if(RT_TERMINAL_SELECT STREQUAL "AUTO" AND RT_TERMINAL_EMISSION AND RT_RECEIVER_GUIDE STREQUAL "3")
        list(APPEND research_args -DWF_TERMINAL_SELECT=2)
      endif()
    endif()
    list(APPEND wave_outputs "${wave_spv}")
    add_custom_command(OUTPUT "${wave_spv}"
      COMMAND ${CMAKE_COMMAND} -E make_directory "${RT_NRI_SHADER_OUTPUT_DIR}"
      COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp -DRT_PATH_WAVE=1 ${research_args}
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${wave_spv}"
      DEPENDS include/live_history.inc shaders/nri_hybrid_direct_shadow.comp shaders/path_wave.glsl include/path_wave.inc include/path_receiver.inc include/shadow_grid.inc include/path_filter.inc include/path_model.inc
        include/surface_optics.inc include/frame_moments.inc include/adaptive_resolve.inc include/active_queue.inc
        include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc VERBATIM)
    if(wave_variant MATCHES "^qualityglass(32)?$" AND NOT shade_VULKAN)
      list(APPEND split_vk_outputs "${wave_spv}.split")
      add_custom_command(OUTPUT "${wave_spv}.split"
        COMMAND ${CMAKE_COMMAND} -E make_directory "${RT_NRI_SHADER_OUTPUT_DIR}"
        COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S comp -DRT_PATH_WAVE=1 -DWF_TEST_SPLIT=1 ${research_args}
          "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${wave_spv}.split"
        DEPENDS include/live_history.inc shaders/nri_hybrid_direct_shadow.comp shaders/path_wave.glsl include/path_wave.inc include/path_receiver.inc include/shadow_grid.inc include/path_filter.inc include/path_model.inc
          include/surface_optics.inc include/frame_moments.inc include/adaptive_resolve.inc include/active_queue.inc
          include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc VERBATIM)
    endif()
    endforeach()
    if(split_vk_outputs)
      add_custom_target(rt_split_material_vk DEPENDS ${split_vk_outputs})
    endif()
    add_custom_target(rt_path_wave_vk DEPENDS ${wave_outputs})
    add_dependencies(rt_nri_vk_gbuffer_probe rt_path_wave_vk)
    if(RT_BUILD_MATERIAL_SER)
      add_custom_command(OUTPUT "${RT_NRI_GBUFFER_SHADOW_SPV}.ser"
        COMMAND ${CMAKE_COMMAND} -E make_directory "${RT_NRI_SHADER_OUTPUT_DIR}"
        COMMAND "${RT_NRI_GLSLANG_VALIDATOR}" -V --target-env vulkan1.2 -S rgen -DRT_SER=1
          "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nri_hybrid_direct_shadow.comp" -o "${RT_NRI_GBUFFER_SHADOW_SPV}.ser"
        DEPENDS include/live_history.inc shaders/nri_hybrid_direct_shadow.comp include/surface_optics.inc include/frame_moments.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc VERBATIM)
      add_custom_target(rt_material_vk_ser DEPENDS "${RT_NRI_GBUFFER_SHADOW_SPV}.ser")
      add_dependencies(rt_nri_vk_gbuffer_probe rt_material_vk_ser)
    endif()
    add_custom_target(rt_nri_vk_gbuffer_shaders DEPENDS
      "${RT_NRI_GBUFFER_VERT_SPV}" "${RT_NRI_GBUFFER_FRAG_SPV}" "${RT_NRI_GBUFFER_SHADOW_SPV}" "${RT_NRI_COMPACT_SPV}")
    add_dependencies(rt_nri_vk_gbuffer_probe rt_nri_vk_gbuffer_shaders)
    message(STATUS "NRI G-buffer SPIR-V will be generated in ${RT_NRI_SHADER_OUTPUT_DIR}")
  else()
    message(STATUS "glslangValidator not found; Vulkan G-buffer shaders must be compiled manually")
  endif()
  if(WIN32 AND NRI_ENABLE_AGILITY_SDK_SUPPORT)
    if(FETCHCONTENT_BASE_DIR)
      set(RT_NRI_AGILITY_SDK_SOURCE_DIR "${FETCHCONTENT_BASE_DIR}/agilitysdk-src")
    else()
      set(RT_NRI_AGILITY_SDK_SOURCE_DIR "${CMAKE_BINARY_DIR}/_deps/agilitysdk-src")
    endif()
    add_custom_command(TARGET rt_nri_probe POST_BUILD
      COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:rt_nri_probe>/D3D12"
      COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "${RT_NRI_AGILITY_SDK_SOURCE_DIR}/build/native/bin/x64/D3D12Core.dll"
        "$<TARGET_FILE_DIR:rt_nri_probe>/D3D12/D3D12Core.dll"
      VERBATIM)
  endif()
endif()
add_executable(rt_stochastic_texture_probe experiments/game/stochastic_texture_probe.cpp)
foreach(probe framegraph normal_cone portal_pvs ray_prediction screen_reflection)
  add_executable(rt_game_${probe}_probe experiments/game/${probe}_probe.cpp)
  # These standalone research probes use assert for their counterexamples.
  if(MSVC)
    target_compile_options(rt_game_${probe}_probe PRIVATE /UNDEBUG)
  else()
    target_compile_options(rt_game_${probe}_probe PRIVATE -UNDEBUG)
  endif()
endforeach()
add_executable(rt_game_shadow_split_renderer_probe experiments/game/shadow_split_renderer_probe.cpp)
target_link_libraries(rt_game_shadow_split_renderer_probe PRIVATE rtcore)
add_executable(rt_game_shadow_split_direct_image experiments/game/shadow_split_direct_image.cpp)
target_link_libraries(rt_game_shadow_split_direct_image PRIVATE rtcore)
add_executable(rt_game_portal_pvs_scene_probe experiments/game/portal_pvs_scene_probe.cpp)
target_link_libraries(rt_game_portal_pvs_scene_probe PRIVATE rtcore)
add_executable(rt_game_screen_reflection_renderer_probe experiments/game/screen_reflection_renderer_probe.cpp)
target_link_libraries(rt_game_screen_reflection_renderer_probe PRIVATE rtcore)
add_executable(rt_game_surfel_3d_probe experiments/game/surfel_3d_probe.cpp)
target_link_libraries(rt_game_surfel_3d_probe PRIVATE rtcore)
add_executable(rt_game_hit_update_renderer_probe experiments/game/hit_update_renderer_probe.cpp)
target_link_libraries(rt_game_hit_update_renderer_probe PRIVATE rtcore)
add_executable(oidn_guides EXCLUDE_FROM_ALL tools/oidn_guides.cpp)
target_link_libraries(oidn_guides PRIVATE rtcore)
add_executable(oidn_emission EXCLUDE_FROM_ALL tools/oidn_emission.cpp)
target_link_libraries(oidn_emission PRIVATE rtcore)
add_executable(rt_edit src/edit.cpp)
target_link_libraries(rt_edit PRIVATE rtcore)
add_executable(rt_hybrid_primary tools/rt_hybrid_primary.cpp)
target_link_libraries(rt_hybrid_primary PRIVATE rtcore)
if(WIN32)
  include(CheckCXXSourceCompiles)
  check_cxx_source_compiles("#include <d3d12.h>\nint main() { return static_cast<int>(D3D12_RAYTRACING_TIER_1_2); }"
    RT_WINDOWS_SDK_HAS_DXR_TIER_12)
  if(RT_WINDOWS_SDK_HAS_DXR_TIER_12)
    add_executable(rt_dxr_tier_caps src/dxr_caps.cpp)
    target_link_libraries(rt_dxr_tier_caps PRIVATE d3d12 dxgi dxguid)
  else()
    message(STATUS "Windows SDK lacks DXR tier 1.2 declarations; rt_dxr_tier_caps is disabled")
  endif()
  add_executable(rt_d3d_dwivedi EXCLUDE_FROM_ALL experiments/renderer-performance/d3d_dwivedi.cpp)
  target_link_libraries(rt_d3d_dwivedi PRIVATE d3d12 dxgi)
  # Optional diagnostics use recent Windows SDK headers and are not required
  # for the normal build or for running the platform-independent tests.
  foreach(probe work_graphs_caps work_graphs_run work_graphs_classify work_graphs_compaction sampler_feedback_probe sampler_feedback_run)
    add_executable(rt_game_${probe} EXCLUDE_FROM_ALL experiments/game/${probe}.cpp)
    target_link_libraries(rt_game_${probe} PRIVATE d3d12 dxgi)
  endforeach()
  set(RT_AGILITY_SDK_DIR "" CACHE PATH "Extracted Microsoft.Direct3D.D3D12 1.722.1-preview NuGet package")
  set(RT_PIX_EVENT_RUNTIME_DIR "" CACHE PATH "Optional extracted WinPixEventRuntime NuGet package for D3D12 profiling markers")
  set(RT_OMM_DXC_DIR "" CACHE PATH "Optional directory containing DXC 1.10.2605.37-preview for the OMM probe")
  option(RT_ENABLE_NRD_PROBE "Build an optional NRD/NRI D3D12 integration probe" OFF)
  set(RT_NRD_ROOT "" CACHE PATH "External NRD v4.18.0 checkout (not copied into this repository)")
  set(RT_NRI_ROOT "" CACHE PATH "External NRI v191 checkout used by NRD (not copied into this repository)")
  set(RT_NRD_LIBRARY "" CACHE FILEPATH "External NRD static library")
  set(RT_NRI_LIBRARY "" CACHE FILEPATH "External NRI import library")
  set(RT_NRI_RUNTIME "" CACHE FILEPATH "External NRI runtime DLL")
  set(RT_SHADERMAKE_LIBRARY "" CACHE FILEPATH "External ShaderMakeBlob static library required by the NRD archive")
  set(RT_NRD_DXC_EXECUTABLE "" CACHE FILEPATH "External DXC executable used to compile the NRD frontend pack shader")
  if(RT_ENABLE_NRD_PROBE)
    foreach(required RT_NRD_ROOT RT_NRI_ROOT RT_NRD_LIBRARY RT_NRI_LIBRARY RT_NRI_RUNTIME RT_SHADERMAKE_LIBRARY RT_NRD_DXC_EXECUTABLE)
      if("${${required}}" STREQUAL "")
        message(FATAL_ERROR "Set ${required} for the optional NRD integration probe")
      endif()
    endforeach()
    add_executable(rt_nrd_probe tools/nrd_probe.cpp)
    option(RT_NRD_RELEASE_SDK "Use a release Agility SDK for NRD" OFF)
    if(RT_NRD_RELEASE_SDK)
      target_compile_definitions(rt_nrd_probe PRIVATE RT_NRD_RELEASE_SDK)
    endif()
    target_include_directories(rt_nrd_probe BEFORE PRIVATE
      "${RT_NRD_ROOT}/Include" "${RT_NRD_ROOT}/Integration"
      "${RT_NRI_ROOT}/Include")
    target_link_libraries(rt_nrd_probe PRIVATE d3d12 dxgi dxguid "${RT_NRD_LIBRARY}" "${RT_NRI_LIBRARY}" "${RT_SHADERMAKE_LIBRARY}")
    set(RT_NRD_PACK_SHADER "${CMAKE_CURRENT_BINARY_DIR}/nrd_pack.dxil")
    add_custom_command(OUTPUT "${RT_NRD_PACK_SHADER}"
      COMMAND "${RT_NRD_DXC_EXECUTABLE}" -T cs_6_6 -E main
        -I "${RT_NRD_ROOT}/Shaders" -Fo "${RT_NRD_PACK_SHADER}"
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nrd_pack.hlsl"
      DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/shaders/nrd_pack.hlsl"
        "${RT_NRD_ROOT}/Shaders/NRD.hlsli" "${RT_NRD_ROOT}/Shaders/NRDConfig.hlsli"
      VERBATIM)
    add_custom_target(rt_nrd_pack_shader DEPENDS "${RT_NRD_PACK_SHADER}")
    add_dependencies(rt_nrd_probe rt_nrd_pack_shader)
    target_compile_definitions(rt_nrd_probe PRIVATE RT_NRD_PACK_SHADER_PATH="${RT_NRD_PACK_SHADER}")
    add_custom_command(TARGET rt_nrd_probe POST_BUILD
      COMMAND ${CMAKE_COMMAND} -E copy_if_different "${RT_NRI_RUNTIME}" "$<TARGET_FILE_DIR:rt_nrd_probe>/NRI.dll"
      VERBATIM)
  endif()
  if(RT_ENABLE_NRD_PROBE)
    if(NOT RT_AGILITY_SDK_DIR)
      message(FATAL_ERROR "Set RT_AGILITY_SDK_DIR for the optional NRD integration probe")
    endif()
    target_include_directories(rt_nrd_probe BEFORE PRIVATE "${RT_AGILITY_SDK_DIR}/build/native/include")
    add_custom_command(TARGET rt_nrd_probe POST_BUILD
      COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:rt_nrd_probe>/D3D12"
      COMMAND ${CMAKE_COMMAND} -E copy_if_different "${RT_AGILITY_SDK_DIR}/build/native/bin/x64/D3D12Core.dll" "$<TARGET_FILE_DIR:rt_nrd_probe>/D3D12/D3D12Core.dll"
      VERBATIM)
  endif()
  set(RT_WARP_SDK_DIR "" CACHE PATH "Optional extracted Microsoft.Direct3D.WARP preview package")
  if(RT_AGILITY_SDK_DIR)
    set(RT_AGILITY_INCLUDE "${RT_AGILITY_SDK_DIR}/build/native/include")
    set(RT_AGILITY_BIN "${RT_AGILITY_SDK_DIR}/build/native/bin/x64")
    if(NOT EXISTS "${RT_AGILITY_INCLUDE}/d3d12.h" OR NOT EXISTS "${RT_AGILITY_BIN}/D3D12Core.dll")
      message(FATAL_ERROR "RT_AGILITY_SDK_DIR must point to the extracted x64 Agility SDK package")
    endif()
    add_executable(rt_dxr_caps src/dxr_caps.cpp)
    target_include_directories(rt_dxr_caps BEFORE PRIVATE "${RT_AGILITY_INCLUDE}")
    target_link_libraries(rt_dxr_caps PRIVATE d3d12 dxgi dxguid)
    target_compile_definitions(rt_dxr_caps PRIVATE RT_DXR_CAPS_PREVIEW=1)
    function(rt_deploy_agility target)
      add_custom_command(TARGET ${target} POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:${target}>/D3D12"
        COMMAND ${CMAKE_COMMAND} -E copy_if_different "${RT_AGILITY_BIN}/D3D12Core.dll" "$<TARGET_FILE_DIR:${target}>/D3D12/D3D12Core.dll"
        VERBATIM)
      if(RT_WARP_SDK_DIR)
        if(NOT EXISTS "${RT_WARP_SDK_DIR}/build/native/bin/x64/d3d10warp.dll")
          message(FATAL_ERROR "RT_WARP_SDK_DIR must point to an extracted x64 WARP package")
        endif()
        add_custom_command(TARGET ${target} POST_BUILD
          COMMAND ${CMAKE_COMMAND} -E copy_if_different "${RT_WARP_SDK_DIR}/build/native/bin/x64/d3d10warp.dll" "$<TARGET_FILE_DIR:${target}>/d3d10warp.dll"
          VERBATIM)
      endif()
    endfunction()
    rt_deploy_agility(rt_dxr_caps)
    if(RT_OMM_DXC_DIR AND EXISTS "${RT_OMM_DXC_DIR}/bin/x64/dxc.exe")
      add_executable(rt_omm_probe src/omm_probe.cpp)
      target_include_directories(rt_omm_probe BEFORE PRIVATE "${RT_AGILITY_INCLUDE}")
      target_link_libraries(rt_omm_probe PRIVATE d3d12 dxgi dxguid)
      rt_deploy_agility(rt_omm_probe)
      set(OMM_SHADER "${CMAKE_CURRENT_BINARY_DIR}/omm_probe.dxil")
      set(OMM_ANYHIT_SHADER "${CMAKE_CURRENT_BINARY_DIR}/omm_probe.anyhit.dxil")
      add_custom_command(OUTPUT "${OMM_SHADER}"
        COMMAND "${RT_OMM_DXC_DIR}/bin/x64/dxc.exe" -T cs_6_9 -HV 2021 -E main -O3 -Fo "${OMM_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/omm_probe.hlsl"
        DEPENDS shaders/omm_probe.hlsl VERBATIM)
      add_custom_command(OUTPUT "${OMM_SHADER}.noomm"
        COMMAND "${RT_OMM_DXC_DIR}/bin/x64/dxc.exe" -T cs_6_9 -HV 2021 -E main -O3 -D RT_PROBE_NO_OMM=1 -Fo "${OMM_SHADER}.noomm" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/omm_probe.hlsl"
        DEPENDS shaders/omm_probe.hlsl VERBATIM)
      add_custom_command(OUTPUT "${OMM_ANYHIT_SHADER}"
        COMMAND "${RT_OMM_DXC_DIR}/bin/x64/dxc.exe" -T lib_6_9 -HV 2021 -O3 -D RT_PROBE_ANYHIT_PIPELINE=1 -Fo "${OMM_ANYHIT_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/omm_probe.hlsl"
        DEPENDS shaders/omm_probe.hlsl VERBATIM)
      add_custom_target(omm_probe_shader DEPENDS "${OMM_SHADER}" "${OMM_SHADER}.noomm" "${OMM_ANYHIT_SHADER}")
      add_dependencies(rt_omm_probe omm_probe_shader)
      target_compile_definitions(rt_omm_probe PRIVATE RT_OMM_SHADER_PATH="${OMM_SHADER}" RT_OMM_ANYHIT_SHADER_PATH="${OMM_ANYHIT_SHADER}")
      target_link_libraries(rt_omm_probe PRIVATE "${RT_OMM_DXC_DIR}/lib/x64/dxcompiler.lib")
      add_custom_command(TARGET rt_omm_probe POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different "${RT_OMM_DXC_DIR}/bin/x64/dxcompiler.dll" "$<TARGET_FILE_DIR:rt_omm_probe>/dxcompiler.dll"
        VERBATIM)
    else()
      message(STATUS "Set RT_OMM_DXC_DIR to build the DXR 1.2 opacity micromap probe")
    endif()
  endif()
  option(RT_ENABLE_DXR "Build the DXR 1.1 inline renderer" ON)
  if(RT_ENABLE_DXR)
    find_program(DXC_EXECUTABLE NAMES dxc)
    if(DXC_EXECUTABLE)
      set(RAY_CONE_SHADER "${CMAKE_CURRENT_BINARY_DIR}/ray_cone_probe.dxil")
      add_custom_command(OUTPUT "${RAY_CONE_SHADER}"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -Fo "${RAY_CONE_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/ray_cone_probe.hlsl"
        DEPENDS shaders/ray_cone_probe.hlsl VERBATIM)
      add_custom_target(ray_cone_shader DEPENDS "${RAY_CONE_SHADER}")
      add_executable(rt_ray_cone_gpu EXCLUDE_FROM_ALL tools/ray_cone_gpu.cpp)
      target_link_libraries(rt_ray_cone_gpu PRIVATE rtcore d3d12 dxgi dxguid)
      target_compile_definitions(rt_ray_cone_gpu PRIVATE RT_RAY_CONE_SHADER_PATH="${RAY_CONE_SHADER}")
      add_dependencies(rt_ray_cone_gpu ray_cone_shader)
      set(DXR_SHADER "${CMAKE_CURRENT_BINARY_DIR}/pathtrace.dxil")
      add_custom_target(rt_transport_dxr
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -D RT_LOCAL_CLOTH=1 -D RT_TRANSPORT_POLICY=1
          -Fo "${DXR_SHADER}.checker.local.policy" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -D RT_LOCAL_CLOTH=1 -D RT_TRANSPORT_POLICY=1 -D RT_PROJECTED_CUTS=1
          -Fo "${DXR_SHADER}.checker.local.cuts.policy" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        VERBATIM)
      add_custom_target(rt_projected_dxr
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_PROJECTED_CUTS=1
          -Fo "${DXR_SHADER}.cuts" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_PROJECTED_CUTS=1 -D RT_CHECKER=1
          -Fo "${DXR_SHADER}.checker.cuts" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_PROJECTED_CUTS=1 -D RT_CHECKER=1 -D RT_LOCAL_CLOTH=1
          -Fo "${DXR_SHADER}.checker.local.cuts" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        VERBATIM)
      add_custom_command(OUTPUT "${DXR_SHADER}"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -Fo "${DXR_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      add_custom_command(OUTPUT "${DXR_SHADER}.spectraldepths"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_SPECTRAL=1 -D RT_SPECTRAL_DEPTHS=1 -Fo "${DXR_SHADER}.spectraldepths" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/spectral.hlsli shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      add_custom_command(OUTPUT "${DXR_SHADER}.spectralpair"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_SPECTRAL=1 -D RT_SPECTRAL_PAIR=1 -Fo "${DXR_SHADER}.spectralpair" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/spectral.hlsli shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      add_custom_command(OUTPUT "${DXR_SHADER}.spectral"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_SPECTRAL=1 -Fo "${DXR_SHADER}.spectral" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/spectral.hlsli shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      add_custom_command(OUTPUT "${DXR_SHADER}.live"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -D RT_LIVE=1
          -Fo "${DXR_SHADER}.live" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/live_history.inc include/surface_optics.inc include/frame_moments.inc VERBATIM)
      add_custom_target(rt_room_dxr)
      foreach(mode roomhq roomprofile roomstill roomstereo roombeam roombeamaudit roomconnections castref castcert castplane)
        set(cast_flags -D RT_CHECKER=1 -D RT_MATCHED_CENTER=1)
        if(mode STREQUAL "roomconnections")
          list(APPEND cast_flags -D RT_ROOM_PROFILE=1 -D RT_ROOM_STILL=1 -D RT_ROOM_CONNECTIONS=1)
        elseif(mode STREQUAL "roombeamaudit")
          list(APPEND cast_flags -D RT_ROOM_PROFILE=1 -D RT_ROOM_STILL=1 -D RT_ROOM_BEAM=1 -D RT_BEAM_AUDIT=1)
        elseif(mode STREQUAL "roombeam")
          list(APPEND cast_flags -D RT_ROOM_PROFILE=1 -D RT_ROOM_STILL=1 -D RT_ROOM_BEAM=1)
        elseif(mode STREQUAL "roomstereo")
          list(APPEND cast_flags -D RT_ROOM_PROFILE=1 -D RT_ROOM_STILL=1 -D RT_STEREO=1)
        elseif(mode STREQUAL "roomstill")
          list(APPEND cast_flags -D RT_ROOM_PROFILE=1 -D RT_ROOM_STILL=1)
        elseif(mode STREQUAL "roomprofile")
          list(APPEND cast_flags -D RT_ROOM_PROFILE=1)
        elseif(NOT mode STREQUAL "roomhq")
          list(APPEND cast_flags -D RT_CAST=1)
        endif()
        if(mode STREQUAL "castplane")
          list(APPEND cast_flags -D RT_CAST_PLANE=1)
        endif()
        if(mode STREQUAL "castcert")
          list(APPEND cast_flags -D RT_CAST_CERT=1)
        endif()
        add_custom_command(TARGET rt_room_dxr POST_BUILD
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${cast_flags}
            -Fo "${DXR_SHADER}.${mode}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          VERBATIM)
      endforeach()
      add_custom_target(rt_matched_dxr
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_MATCHED_CENTER=1
          -Fo "${DXR_SHADER}.matched" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        VERBATIM)
      add_custom_target(rt_lean_gi_dxr
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -D RT_LIVE=1 -D RT_LIVE_INDIRECT=1 -D RT_MOTION_GI=1 -D RT_LEAN_MOTION=1
          -Fo "${DXR_SHADER}.live.lean" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        VERBATIM)
      add_custom_target(rt_motion_gi_dxr
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -D RT_LIVE=1 -D RT_LIVE_INDIRECT=1 -D RT_MOTION_GI=1
          -Fo "${DXR_SHADER}.live.motion" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        VERBATIM)
      foreach(mode cachegi motionaudit cacheaudit)
        set(cache_args "")
        if(NOT mode STREQUAL "motionaudit")
          list(APPEND cache_args -D RT_CACHE_PLANE=1)
        endif()
        if(NOT mode STREQUAL "cachegi")
          list(APPEND cache_args -D RT_CACHE_AUDIT=1)
        endif()
        add_custom_command(TARGET rt_motion_gi_dxr POST_BUILD
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -D RT_LIVE=1 -D RT_LIVE_INDIRECT=1 -D RT_MOTION_GI=1
            ${cache_args} -Fo "${DXR_SHADER}.live.${mode}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          VERBATIM)
      endforeach()
      add_custom_target(rt_live_gi_dxr
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -D RT_LIVE=1 -D RT_LIVE_INDIRECT=1
          -Fo "${DXR_SHADER}.live.gi" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        VERBATIM)
      add_custom_target(rt_haar_dxr
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -D RT_LIVE=1 -D RT_HAAR_HISTORY=1
          -Fo "${DXR_SHADER}.live.haar" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        VERBATIM)
      add_custom_command(OUTPUT "${DXR_SHADER}.live.svgf"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -D RT_LIVE=1 -D RT_VGF=2
          -Fo "${DXR_SHADER}.live.svgf" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS "${DXR_SHADER}.live" include/variance_tile.inc VERBATIM)
      add_custom_target(rt_live_shader DEPENDS "${DXR_SHADER}.live" "${DXR_SHADER}.live.svgf")
      add_custom_command(OUTPUT "${DXR_SHADER}.checker"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -Fo "${DXR_SHADER}.checker" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      add_custom_command(OUTPUT "${DXR_SHADER}.checker.local"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_CHECKER=1 -D RT_LOCAL_CLOTH=1 -Fo "${DXR_SHADER}.checker.local" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      foreach(link_variant normal checker nostats nostats_checker)
        set(link_args -D RT_LIGHT_LINK=1)
        set(link_output "${DXR_SHADER}")
        if(link_variant MATCHES "^nostats")
          list(APPEND link_args -D RT_NO_STATS=1)
          string(APPEND link_output ".nostats")
        endif()
        if(link_variant MATCHES "checker$")
          list(APPEND link_args -D RT_CHECKER=1)
          string(APPEND link_output ".checker")
        endif()
        string(APPEND link_output ".link")
        add_custom_command(OUTPUT "${link_output}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${link_args} -Fo "${link_output}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
        list(APPEND formula_variants "${link_output}")
      endforeach()
      # Same-sample first-hit albedo/normal output, independent of probe 7.
      foreach(guide_checker plain checker)
        foreach(guide_alpha opaque alpha)
          foreach(guide_link unlinked linked)
           foreach(guide_env plain envnee)
            set(guide_args -D RT_NO_STATS=1 -D RT_DENOISE_AOV=1)
            set(guide_output "${DXR_SHADER}.nostats")
            if(guide_checker STREQUAL "checker")
              list(APPEND guide_args -D RT_CHECKER=1)
              string(APPEND guide_output ".checker")
            endif()
            if(guide_alpha STREQUAL "alpha")
              list(APPEND guide_args -D RT_ALPHA_CUTOUT=1)
              string(APPEND guide_output ".alpha")
            endif()
            if(guide_link STREQUAL "linked")
              list(APPEND guide_args -D RT_LIGHT_LINK=1)
              string(APPEND guide_output ".link")
            endif()
            if(guide_env STREQUAL "envnee")
              list(APPEND guide_args -D RT_ENV_NEE=1)
              string(APPEND guide_output ".envnee")
            endif()
            string(APPEND guide_output ".denoise")
            add_custom_command(OUTPUT "${guide_output}"
              COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${guide_args} -Fo "${guide_output}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
              DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
            list(APPEND formula_variants "${guide_output}")
           endforeach()
          endforeach()
        endforeach()
      endforeach()
      foreach(mix_variant normal checker link checker_link)
        set(mix_args -D RT_NO_STATS=1 -D RT_LIGHT_MIX=1)
        set(mix_output "${DXR_SHADER}.nostats")
        if(mix_variant MATCHES "checker")
          list(APPEND mix_args -D RT_CHECKER=1)
          string(APPEND mix_output ".checker")
        endif()
        if(mix_variant MATCHES "link")
          list(APPEND mix_args -D RT_LIGHT_LINK=1)
          string(APPEND mix_output ".link")
        endif()
        string(APPEND mix_output ".mix")
        add_custom_command(OUTPUT "${mix_output}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${mix_args} -Fo "${mix_output}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
        list(APPEND formula_variants "${mix_output}")
      endforeach()
      set(ALPHA_SHADER "${CMAKE_CURRENT_BINARY_DIR}/pathtrace_alpha.dxil")
      add_custom_command(OUTPUT "${ALPHA_SHADER}"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_ALPHA_CUTOUT=1 -Fo "${ALPHA_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      add_custom_command(OUTPUT "${ALPHA_SHADER}.checker"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_ALPHA_CUTOUT=1 -D RT_CHECKER=1 -Fo "${ALPHA_SHADER}.checker" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      # Existing alpha-only files keep their names. Combined variants use the
      # common shader prefix and the same suffix order as readShader().
      foreach(alpha_variant link checker_link nostats_link nostats_checker_link nostats_mix nostats_checker_mix nostats_link_mix nostats_checker_link_mix)
        set(alpha_args -D RT_ALPHA_CUTOUT=1)
        set(alpha_output "${DXR_SHADER}")
        if(alpha_variant MATCHES "^nostats")
          list(APPEND alpha_args -D RT_NO_STATS=1)
          string(APPEND alpha_output ".nostats")
        endif()
        if(alpha_variant MATCHES "checker")
          list(APPEND alpha_args -D RT_CHECKER=1)
          string(APPEND alpha_output ".checker")
        endif()
        string(APPEND alpha_output ".alpha")
        if(alpha_variant MATCHES "link")
          list(APPEND alpha_args -D RT_LIGHT_LINK=1)
          string(APPEND alpha_output ".link")
        endif()
        if(alpha_variant MATCHES "mix")
          list(APPEND alpha_args -D RT_LIGHT_MIX=1)
          string(APPEND alpha_output ".mix")
        endif()
        add_custom_command(OUTPUT "${alpha_output}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${alpha_args} -Fo "${alpha_output}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
        list(APPEND formula_variants "${alpha_output}")
      endforeach()
      # Opt-in environment NEE shares existing texture, alpha, linking and
      # Light Mix variants; the baseline shader remains unchanged.
      foreach(env_stats stats nostats)
        foreach(env_checker plain checker)
          foreach(env_alpha opaque alpha)
            foreach(env_link unlinked link)
              foreach(env_mix ordinary mix)
                if(env_mix STREQUAL "mix" AND env_stats STREQUAL "stats")
                  continue()
                endif()
                set(env_args -D RT_ENV_NEE=1)
                set(env_output "${DXR_SHADER}")
                if(env_stats STREQUAL "nostats")
                  list(APPEND env_args -D RT_NO_STATS=1)
                  string(APPEND env_output ".nostats")
                endif()
                if(env_checker STREQUAL "checker")
                  list(APPEND env_args -D RT_CHECKER=1)
                  string(APPEND env_output ".checker")
                endif()
                if(env_alpha STREQUAL "alpha")
                  list(APPEND env_args -D RT_ALPHA_CUTOUT=1)
                  string(APPEND env_output ".alpha")
                endif()
                if(env_link STREQUAL "link")
                  list(APPEND env_args -D RT_LIGHT_LINK=1)
                  string(APPEND env_output ".link")
                endif()
                if(env_mix STREQUAL "mix")
                  list(APPEND env_args -D RT_LIGHT_MIX=1)
                  string(APPEND env_output ".mix")
                endif()
                string(APPEND env_output ".envnee")
                add_custom_command(OUTPUT "${env_output}"
                  COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${env_args} -Fo "${env_output}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
                  DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
                list(APPEND formula_variants "${env_output}")
              endforeach()
            endforeach()
          endforeach()
        endforeach()
      endforeach()
      set(NOSTATS_SHADER "${CMAKE_CURRENT_BINARY_DIR}/pathtrace.dxil.nostats")
      set(RIS_SHADER "${CMAKE_CURRENT_BINARY_DIR}/pathtrace.dxil.ris")
      set(WAVEFRONT_GENERATE_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_primary_generate.dxil")
      set(WAVEFRONT_INTERSECT_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_primary_intersect.dxil")
      set(WAVEFRONT_COMPACT_GENERATE_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_compact_generate.dxil")
      set(WAVEFRONT_COMPACT_INTERSECT_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_compact_intersect.dxil")
      set(WAVEFRONT_COMPACT_SHADE_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_compact_shade.dxil")
      set(WAVEFRONT_BOUNCE_INTERSECT_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_bounce_intersect.dxil")
      set(WAVEFRONT_BOUNCE_SHADE_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_bounce_shade.dxil")
      set(WAVEFRONT_TRANSPORT_INTERSECT_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_transport_intersect.dxil")
      set(WAVEFRONT_TRANSPORT_GROUPED_INTERSECT_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_transport_grouped_intersect.dxil")
      set(WAVEFRONT_TRANSPORT_SHADE_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_transport_shade.dxil")
      set(WAVEFRONT_TRANSPORT_DEPTH3_SHADE_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_transport_depth3_shade.dxil")
      set(WAVEFRONT_TRANSPORT_SECOND_SHADE_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_transport_second_shade.dxil")
      set(WAVEFRONT_TRANSPORT_DISPATCH_ARGS_SHADER "${CMAKE_CURRENT_BINARY_DIR}/wavefront_transport_dispatch_args.dxil")
      foreach(variant generate intersect compact_generate compact_intersect compact_shade bounce_intersect bounce_shade transport_intersect transport_grouped_intersect transport_shade transport_depth3_shade transport_second_shade transport_dispatch_args)
        if(variant STREQUAL "generate" OR variant STREQUAL "compact_generate")
          set(entry wavefrontGenerate)
        elseif(variant STREQUAL "compact_shade")
          set(entry wavefrontShade)
        elseif(variant STREQUAL "bounce_intersect")
          set(entry wavefrontBounceIntersect)
        elseif(variant STREQUAL "bounce_shade")
          set(entry wavefrontBounceShade)
        elseif(variant STREQUAL "transport_intersect")
          set(entry wavefrontBounceIntersect)
        elseif(variant STREQUAL "transport_grouped_intersect")
          set(entry wavefrontBounceIntersect)
        elseif(variant STREQUAL "transport_shade")
          set(entry wavefrontBounceShade)
        elseif(variant STREQUAL "transport_depth3_shade" OR variant STREQUAL "transport_second_shade")
          set(entry wavefrontBounceShade)
        elseif(variant STREQUAL "transport_dispatch_args")
          set(entry wavefrontBuildDispatch)
        else()
          set(entry wavefrontIntersect)
        endif()
        if(variant STREQUAL "compact_generate")
          set(output "${WAVEFRONT_COMPACT_GENERATE_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1)
        elseif(variant STREQUAL "compact_intersect")
          set(output "${WAVEFRONT_COMPACT_INTERSECT_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1)
        elseif(variant STREQUAL "compact_shade")
          set(output "${WAVEFRONT_COMPACT_SHADE_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1)
        elseif(variant STREQUAL "bounce_intersect")
          set(output "${WAVEFRONT_BOUNCE_INTERSECT_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1 -D RT_WAVEFRONT_BOUNCE=1)
        elseif(variant STREQUAL "bounce_shade")
          set(output "${WAVEFRONT_BOUNCE_SHADE_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1 -D RT_WAVEFRONT_BOUNCE=1)
        elseif(variant STREQUAL "transport_intersect")
          set(output "${WAVEFRONT_TRANSPORT_INTERSECT_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1 -D RT_WAVEFRONT_BOUNCE=1 -D RT_WAVEFRONT_TRANSPORT=1)
        elseif(variant STREQUAL "transport_grouped_intersect")
          set(output "${WAVEFRONT_TRANSPORT_GROUPED_INTERSECT_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1 -D RT_WAVEFRONT_BOUNCE=1 -D RT_WAVEFRONT_TRANSPORT=1 -D RT_WAVEFRONT_GROUP_APPEND=1)
        elseif(variant STREQUAL "transport_shade")
          set(output "${WAVEFRONT_TRANSPORT_SHADE_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1 -D RT_WAVEFRONT_BOUNCE=1 -D RT_WAVEFRONT_TRANSPORT=1)
        elseif(variant STREQUAL "transport_depth3_shade")
          set(output "${WAVEFRONT_TRANSPORT_DEPTH3_SHADE_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1 -D RT_WAVEFRONT_BOUNCE=1 -D RT_WAVEFRONT_TRANSPORT=1 -D RT_WAVEFRONT_DEPTH3=1)
        elseif(variant STREQUAL "transport_second_shade")
          set(output "${WAVEFRONT_TRANSPORT_SECOND_SHADE_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1 -D RT_WAVEFRONT_BOUNCE=1 -D RT_WAVEFRONT_TRANSPORT=1 -D RT_WAVEFRONT_QUEUE_SECOND=1)
        elseif(variant STREQUAL "transport_dispatch_args")
          set(output "${WAVEFRONT_TRANSPORT_DISPATCH_ARGS_SHADER}")
          set(compact_define -D RT_WAVEFRONT_COMPACT=1 -D RT_WAVEFRONT_BOUNCE=1 -D RT_WAVEFRONT_TRANSPORT=1 -D RT_WAVEFRONT_BUILD_DISPATCH=1)
        elseif(variant STREQUAL "generate")
          set(output "${WAVEFRONT_GENERATE_SHADER}")
          set(compact_define)
        else()
          set(output "${WAVEFRONT_INTERSECT_SHADER}")
          set(compact_define)
        endif()
        add_custom_command(OUTPUT "${output}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E ${entry} -O3 -D RT_NO_STATS=1 -D RT_WAVEFRONT_PRIMARY=1
            ${compact_define}
            -Fo "${output}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h
            include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      endforeach()
      add_custom_command(OUTPUT "${RIS_SHADER}"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_RIS=1 -Fo "${RIS_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      add_custom_command(OUTPUT "${RIS_SHADER}.nostats"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_RIS=1 -D RT_NO_STATS=1 -Fo "${RIS_SHADER}.nostats" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      set(SPATIAL_SHADER "${CMAKE_CURRENT_BINARY_DIR}/pathtrace.dxil.spatial")
      foreach(entry main spatialMain temporalMain pairMain matchMain)
        set(spatial_source shaders/pathtrace.hlsl)
        if(entry STREQUAL "main")
          set(suffix nostats)
        elseif(entry STREQUAL "spatialMain")
          set(suffix merge)
        elseif(entry MATCHES "^(pair|match)Main$")
          set(suffix "${CMAKE_MATCH_1}")
          set(spatial_source shaders/restir_pairs.hlsl)
        else()
          set(suffix temporal)
        endif()
        add_custom_command(OUTPUT "${SPATIAL_SHADER}.${suffix}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E ${entry} -O3 -D RT_RIS=1 -D RT_RIS_SPATIAL=1 -D RT_NO_STATS=1
            -Fo "${SPATIAL_SHADER}.${suffix}" "${CMAKE_CURRENT_SOURCE_DIR}/${spatial_source}"
          DEPENDS ${spatial_source} shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
        list(APPEND formula_variants "${SPATIAL_SHADER}.${suffix}")
      endforeach()
      add_custom_command(OUTPUT "${NOSTATS_SHADER}"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_NO_STATS=1 -Fo "${NOSTATS_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      add_custom_command(OUTPUT "${NOSTATS_SHADER}.checker"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_NO_STATS=1 -D RT_CHECKER=1 -Fo "${NOSTATS_SHADER}.checker" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      add_custom_command(OUTPUT "${NOSTATS_SHADER}.staticgi"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_NO_STATS=1 -D RT_GI_STATIC=1 -Fo "${NOSTATS_SHADER}.staticgi" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      add_custom_command(OUTPUT "${NOSTATS_SHADER}.checker.staticgi"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_NO_STATS=1 -D RT_CHECKER=1 -D RT_GI_STATIC=1 -Fo "${NOSTATS_SHADER}.checker.staticgi" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      # Bound the DXIL set. Other combinations keep the generic static GI binary.
      foreach(profile surface plain opaque)
        set(profile_defs -D RT_NO_STATS=1 -D RT_GI_STATIC=1 -D RT_SCENE_UNIFORM=1)
        if(NOT profile STREQUAL "surface")
          list(APPEND profile_defs -D RT_SCENE_PLAIN=1)
        endif()
        if(profile STREQUAL "opaque")
          list(APPEND profile_defs -D RT_SCENE_OPAQUE=1)
        endif()
        foreach(texture base checker)
          set(output "${NOSTATS_SHADER}")
          set(defs ${profile_defs})
          if(texture STREQUAL "checker")
            string(APPEND output ".checker")
            list(APPEND defs -D RT_CHECKER=1)
          endif()
          string(APPEND output ".staticgi.${profile}")
          add_custom_command(OUTPUT "${output}"
            COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${defs} -Fo "${output}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
            DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
          list(APPEND formula_variants "${output}")
        endforeach()
      endforeach()
      list(APPEND formula_variants "${NOSTATS_SHADER}.staticgi" "${NOSTATS_SHADER}.checker.staticgi")
      add_custom_command(OUTPUT "${NOSTATS_SHADER}.checker.stochastic"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_NO_STATS=1 -D RT_CHECKER=1 -D RT_STOCHASTIC_ALBEDO=1 -Fo "${NOSTATS_SHADER}.checker.stochastic" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/stochastic_albedo.hlsli shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      list(APPEND formula_variants "${NOSTATS_SHADER}.checker.stochastic")
      add_custom_command(OUTPUT "${NOSTATS_SHADER}.checker.stochastic-normal"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_NO_STATS=1 -D RT_CHECKER=1 -D RT_STOCHASTIC_NORMAL=1 -Fo "${NOSTATS_SHADER}.checker.stochastic-normal" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/stochastic_normal.hlsli shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      list(APPEND formula_variants "${NOSTATS_SHADER}.checker.stochastic-normal")
      add_custom_command(OUTPUT "${NOSTATS_SHADER}.checker.stochastic.stochastic-normal"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_NO_STATS=1 -D RT_CHECKER=1 -D RT_STOCHASTIC_ALBEDO=1 -D RT_STOCHASTIC_NORMAL=1 -Fo "${NOSTATS_SHADER}.checker.stochastic.stochastic-normal" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/stochastic_albedo.hlsli shaders/stochastic_normal.hlsli shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      list(APPEND formula_variants "${NOSTATS_SHADER}.checker.stochastic.stochastic-normal")
      set(NOSHADOW_SHADER "${CMAKE_CURRENT_BINARY_DIR}/pathtrace.dxil.nostats.noshadow")
      add_custom_command(OUTPUT "${NOSHADOW_SHADER}"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_NO_STATS=1 -D RT_ABLATE_NO_SHADOW_TRAVERSAL=1 -Fo "${NOSHADOW_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      set(SPECIAL_SHADER "${CMAKE_CURRENT_BINARY_DIR}/fast_surface.dxil")
      add_custom_command(OUTPUT "${SPECIAL_SHADER}"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_FAST_SURFACE=1 -Fo "${SPECIAL_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
      foreach(mask 1 2 4 8 15 32)
        set(variant "${DXR_SHADER}.${mask}")
        add_custom_command(OUTPUT "${variant}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_FORMULA=${mask} -Fo "${variant}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
        list(APPEND formula_variants "${variant}")
      endforeach()
      foreach(probe 11 12 13 14 15)
        set(variant "${DXR_SHADER}.probe${probe}")
        add_custom_command(OUTPUT "${variant}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D MH_MODE=${probe} -Fo "${variant}" "${CMAKE_CURRENT_SOURCE_DIR}/experiments/renderer-performance/dxr_multi_hit.hlsl"
          DEPENDS experiments/renderer-performance/dxr_multi_hit.hlsl shaders/pathtrace.hlsl VERBATIM)
        list(APPEND formula_variants "${variant}")
      endforeach()
      foreach(probe 1 2 3 4 5 6 7 8 9 10)
        set(variant "${DXR_SHADER}.probe${probe}")
        add_custom_command(OUTPUT "${variant}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_PROBE=${probe} -Fo "${variant}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
        list(APPEND formula_variants "${variant}")
      endforeach()
      foreach(lanes 2 4)
        set(variant "${DXR_SHADER}.lanes${lanes}")
        add_custom_command(OUTPUT "${variant}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_LANES=${lanes} -Fo "${variant}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
        list(APPEND formula_variants "${variant}")
      endforeach()
      set(MIRROR_FILTER "${CMAKE_CURRENT_BINARY_DIR}/mirror_filter.dxil")
      add_custom_command(OUTPUT "${MIRROR_FILTER}"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -Fo "${MIRROR_FILTER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/mirror_filter.hlsl"
        DEPENDS shaders/mirror_filter.hlsl VERBATIM)
      add_custom_target(dxr_shader DEPENDS "${DXR_SHADER}.sum" "${DXR_SHADER}.tiles" "${MIRROR_FILTER}" "${DXR_SHADER}" "${DXR_SHADER}.checker" "${DXR_SHADER}.checker.local" "${DXR_SHADER}.spectral" "${DXR_SHADER}.spectralpair" "${DXR_SHADER}.spectraldepths" "${ALPHA_SHADER}" "${ALPHA_SHADER}.checker" "${SPECIAL_SHADER}" "${NOSTATS_SHADER}" "${NOSTATS_SHADER}.checker" "${NOSHADOW_SHADER}" "${RIS_SHADER}" "${RIS_SHADER}.nostats" "${WAVEFRONT_GENERATE_SHADER}" "${WAVEFRONT_INTERSECT_SHADER}" "${WAVEFRONT_COMPACT_GENERATE_SHADER}" "${WAVEFRONT_COMPACT_INTERSECT_SHADER}" "${WAVEFRONT_COMPACT_SHADE_SHADER}" "${WAVEFRONT_BOUNCE_INTERSECT_SHADER}" "${WAVEFRONT_BOUNCE_SHADE_SHADER}" "${WAVEFRONT_TRANSPORT_INTERSECT_SHADER}" "${WAVEFRONT_TRANSPORT_GROUPED_INTERSECT_SHADER}" "${WAVEFRONT_TRANSPORT_SHADE_SHADER}" "${WAVEFRONT_TRANSPORT_DEPTH3_SHADE_SHADER}" "${WAVEFRONT_TRANSPORT_SECOND_SHADE_SHADER}" "${WAVEFRONT_TRANSPORT_DISPATCH_ARGS_SHADER}" ${formula_variants})
      set(VOLUME_SHADER "${CMAKE_CURRENT_BINARY_DIR}/volume.dxil")
      add_custom_command(OUTPUT "${VOLUME_SHADER}"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_VOLUME=1 -Fo "${VOLUME_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli shaders/medium_grid.hlsli VERBATIM)
      add_custom_command(OUTPUT "${VOLUME_SHADER}.checker"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_VOLUME=1 -D RT_CHECKER=1
          -Fo "${VOLUME_SHADER}.checker" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli shaders/medium_grid.hlsli VERBATIM)
      add_custom_command(OUTPUT "${VOLUME_SHADER}.checker.local"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_VOLUME=1 -D RT_CHECKER=1 -D RT_LOCAL_CLOTH=1
          -Fo "${VOLUME_SHADER}.checker.local" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
        DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli shaders/medium_grid.hlsli VERBATIM)
      add_custom_command(OUTPUT "${DXR_SHADER}.sum"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -Fo "${DXR_SHADER}.sum" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/batch_sum.hlsl"
        DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/shaders/batch_sum.hlsl" VERBATIM)
      add_custom_command(OUTPUT "${DXR_SHADER}.tiles"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -Fo "${DXR_SHADER}.tiles" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/indirect_tiles.hlsl"
        DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/shaders/indirect_tiles.hlsl" VERBATIM)
      foreach(suffix IN ITEMS ".uniform" ".uniform.checker")
        set(volume_args -D RT_VOLUME=1 -D RT_HOMOGENEOUS_ONLY=1)
        if(suffix STREQUAL ".uniform.checker")
          list(APPEND volume_args -D RT_CHECKER=1)
        endif()
        add_custom_command(OUTPUT "${VOLUME_SHADER}${suffix}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${volume_args}
            -Fo "${VOLUME_SHADER}${suffix}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli shaders/medium_grid.hlsli VERBATIM)
      endforeach()
      add_custom_target(dxr_volume DEPENDS "${VOLUME_SHADER}.checker.local" "${VOLUME_SHADER}" "${VOLUME_SHADER}.checker"
        "${VOLUME_SHADER}.uniform" "${VOLUME_SHADER}.uniform.checker")
      add_executable(rt_dxr src/dxr.cpp)
      enable_gpu_allocator(rt_dxr)
      enable_parallel_readback(rt_dxr)
      target_link_libraries(rt_dxr PRIVATE rtcore d3d12 dxgi dxguid)
      set(HYBRID_PRIMARY_VS "${CMAKE_CURRENT_BINARY_DIR}/dxr_hybrid_primary.vs.dxil")
      add_custom_command(OUTPUT "${HYBRID_PRIMARY_VS}"
        COMMAND "${DXC_EXECUTABLE}" -T vs_6_0 -E main -O3 -Fo "${HYBRID_PRIMARY_VS}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/dxr_hybrid_primary_vs.hlsl"
        DEPENDS shaders/dxr_hybrid_primary_vs.hlsl VERBATIM)
      set(HYBRID_PRIMARY_PS "${CMAKE_CURRENT_BINARY_DIR}/dxr_hybrid_primary.ps.dxil")
      add_custom_command(OUTPUT "${HYBRID_PRIMARY_PS}"
        COMMAND "${DXC_EXECUTABLE}" -T ps_6_1 -E main -O3 -Fo "${HYBRID_PRIMARY_PS}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/dxr_hybrid_primary_ps.hlsl"
        DEPENDS shaders/dxr_hybrid_primary_ps.hlsl VERBATIM)
      set(HYBRID_SHADOW_SHADER "${CMAKE_CURRENT_BINARY_DIR}/dxr_hybrid_shadow.cs.dxil")
      add_custom_command(OUTPUT "${HYBRID_SHADOW_SHADER}"
        COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -Fo "${HYBRID_SHADOW_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/dxr_hybrid_shadow.hlsl"
        DEPENDS shaders/dxr_hybrid_shadow.hlsl VERBATIM)
      add_custom_target(dxr_hybrid_primary_shaders DEPENDS "${HYBRID_PRIMARY_VS}" "${HYBRID_PRIMARY_PS}" "${HYBRID_SHADOW_SHADER}")
      add_executable(rt_dxr_hybrid_primary tools/dxr_hybrid_primary.cpp)
      target_link_libraries(rt_dxr_hybrid_primary PRIVATE rtcore d3d12 dxgi dxguid)
      add_dependencies(rt_dxr_hybrid_primary dxr_hybrid_primary_shaders)
      if(RT_PIX_EVENT_RUNTIME_DIR)
        foreach(required
            "${RT_PIX_EVENT_RUNTIME_DIR}/Include/WinPixEventRuntime/pix3.h"
            "${RT_PIX_EVENT_RUNTIME_DIR}/bin/x64/WinPixEventRuntime.lib"
            "${RT_PIX_EVENT_RUNTIME_DIR}/bin/x64/WinPixEventRuntime.dll")
          if(NOT EXISTS "${required}")
            message(FATAL_ERROR "RT_PIX_EVENT_RUNTIME_DIR is missing ${required}")
          endif()
        endforeach()
        target_include_directories(rt_dxr PRIVATE "${RT_PIX_EVENT_RUNTIME_DIR}/Include/WinPixEventRuntime")
        target_link_libraries(rt_dxr PRIVATE "${RT_PIX_EVENT_RUNTIME_DIR}/bin/x64/WinPixEventRuntime.lib")
        target_compile_definitions(rt_dxr PRIVATE RT_PIX_EVENTS=1 USE_PIX=1 USE_PIX_SUPPORTED_ARCHITECTURE=1)
        add_custom_command(TARGET rt_dxr POST_BUILD
          COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${RT_PIX_EVENT_RUNTIME_DIR}/bin/x64/WinPixEventRuntime.dll" "$<TARGET_FILE_DIR:rt_dxr>/WinPixEventRuntime.dll"
          VERBATIM)
      endif()
      target_compile_definitions(rt_dxr PRIVATE RT_FILTER_PATH="${MIRROR_FILTER}" RT_VOLUME_SHADER_PATH="${VOLUME_SHADER}" RT_DXR_SHADER_PATH="${DXR_SHADER}" RT_ALPHA_SHADER_PATH="${ALPHA_SHADER}" RT_SPECIAL_SHADER_PATH="${SPECIAL_SHADER}" RT_WAVEFRONT_GENERATE_SHADER_PATH="${WAVEFRONT_GENERATE_SHADER}" RT_WAVEFRONT_INTERSECT_SHADER_PATH="${WAVEFRONT_INTERSECT_SHADER}" RT_WAVEFRONT_COMPACT_GENERATE_SHADER_PATH="${WAVEFRONT_COMPACT_GENERATE_SHADER}" RT_WAVEFRONT_COMPACT_INTERSECT_SHADER_PATH="${WAVEFRONT_COMPACT_INTERSECT_SHADER}" RT_WAVEFRONT_COMPACT_SHADE_SHADER_PATH="${WAVEFRONT_COMPACT_SHADE_SHADER}" RT_WAVEFRONT_BOUNCE_INTERSECT_SHADER_PATH="${WAVEFRONT_BOUNCE_INTERSECT_SHADER}" RT_WAVEFRONT_BOUNCE_SHADE_SHADER_PATH="${WAVEFRONT_BOUNCE_SHADE_SHADER}" RT_WAVEFRONT_TRANSPORT_INTERSECT_SHADER_PATH="${WAVEFRONT_TRANSPORT_INTERSECT_SHADER}" RT_WAVEFRONT_TRANSPORT_GROUPED_INTERSECT_SHADER_PATH="${WAVEFRONT_TRANSPORT_GROUPED_INTERSECT_SHADER}" RT_WAVEFRONT_TRANSPORT_SHADE_SHADER_PATH="${WAVEFRONT_TRANSPORT_SHADE_SHADER}" RT_WAVEFRONT_TRANSPORT_DEPTH3_SHADE_SHADER_PATH="${WAVEFRONT_TRANSPORT_DEPTH3_SHADE_SHADER}" RT_WAVEFRONT_TRANSPORT_SECOND_SHADE_SHADER_PATH="${WAVEFRONT_TRANSPORT_SECOND_SHADE_SHADER}" RT_WAVEFRONT_TRANSPORT_DISPATCH_ARGS_SHADER_PATH="${WAVEFRONT_TRANSPORT_DISPATCH_ARGS_SHADER}")
      if(RT_WINDOWS_SDK_HAS_DXR_TIER_12)
        target_compile_definitions(rt_dxr PRIVATE RT_DXR_HAS_TIER_12=1)
      endif()
      add_dependencies(rt_dxr dxr_shader dxr_volume rt_live_shader)
      option(RT_BUILD_MATERIAL_SER "Compile hardware SER ray generation shaders" OFF)
      set(RT_MATERIAL_SER_SDK_DIR "" CACHE PATH "Optional unpacked D3D12 Agility SDK for material SER")
      foreach(variant hot hot_checker vector vector_checker fullhot fullhot_checker fullvector fullvector_checker segment segment_checker cost cost_checker fullsegment fullsegment_checker fullcost fullcost_checker base checker research research_checker roulette roulette_checker glass glass_checker ntc ntc_checker ntcglass ntcglass_checker quality quality_checker qualityglass qualityglass_checker qualityglasscounts qualityglasscounts_checker lightlayers lightlayers_checker albedoguide albedoguide_checker junkshop junkshop_checker)
        set(wave_dxil "${DXR_SHADER}.wave")
        set(wave_args -D RT_PATH_WAVE=1 -D RT_NO_STATS=1)
        if(variant MATCHES "^qualityglass(_checker)?$")
          list(APPEND wave_args ${shade_DXR})
        endif()
        if(variant MATCHES "^(qualityglass|lightlayers)(_checker)?$")
          list(APPEND wave_args ${studio_guide_args} ${suffix_DXR})
        endif()
        if(variant MATCHES "^(full)?(segment|cost|hot|vector)(_checker)?$")
          string(REGEX REPLACE "_checker$" "" budget_name "${variant}")
          string(APPEND wave_dxil ".${budget_name}")
          if(variant MATCHES "hot|vector")
            list(APPEND wave_args -D WF_HOT_BIN=1)
            if(variant MATCHES "vector")
              list(APPEND wave_args -D WF_VECTOR_BIN=1)
            endif()
          else()
            list(APPEND wave_args -D WF_SEGMENT_COST=1)
          endif()
          if(variant MATCHES "cost")
            list(APPEND wave_args -D WF_SUFFIX_COST=1)
          endif()
          if(variant MATCHES "^full")
            list(APPEND wave_args -D WF_RGB8=1 -D WF_CLEAR_SHADOW=1)
          endif()
        elseif(variant MATCHES "^lightlayers")
          list(APPEND wave_args -D WF_RGB8=1 -D WF_CLEAR_SHADOW=1 -D WF_LIGHT_LAYERS=1)
          string(APPEND wave_dxil ".lightlayers")
        elseif(variant MATCHES "^albedoguide")
          list(APPEND wave_args -D WF_RGB8=1 -D WF_CLEAR_SHADOW=1 -D WF_ALBEDO_GUIDE=1)
          string(APPEND wave_dxil ".albedoguide")
        elseif(variant MATCHES "^junkshop")
          list(APPEND wave_args -D WF_RGB8=1 -D WF_CLEAR_SHADOW=1 -D WF_JUNKSHOP=1)
          string(APPEND wave_dxil ".junkshop")
        elseif(variant MATCHES "^quality")
          list(APPEND wave_args -D WF_RGB8=1)
          if(variant MATCHES "^qualityglass")
            string(APPEND wave_dxil ".qualityglass")
            list(APPEND wave_args -D WF_CLEAR_SHADOW=1)
            if(variant MATCHES "^qualityglasscounts")
              string(APPEND wave_dxil ".counts")
              list(APPEND wave_args -D WF_RESEARCH=1)
            endif()
          else()
            string(APPEND wave_dxil ".quality")
          endif()
        elseif(variant MATCHES "^ntc")
          list(APPEND wave_args -D WF_NTC=1)
          if(variant MATCHES "^ntcglass")
            string(APPEND wave_dxil ".ntcglass")
            list(APPEND wave_args -D WF_CLEAR_SHADOW=1)
          else()
            string(APPEND wave_dxil ".ntc")
          endif()
        elseif(variant MATCHES "^glass")
          string(APPEND wave_dxil ".glass")
          list(APPEND wave_args -D WF_CLEAR_SHADOW=1)
        elseif(variant MATCHES "^research")
          string(APPEND wave_dxil ".research")
          list(APPEND wave_args -D WF_RESEARCH=1)
        elseif(variant MATCHES "^roulette")
          string(APPEND wave_dxil ".roulette")
          list(APPEND wave_args -D WF_ROULETTE=1)
        endif()
        if(variant MATCHES "checker$")
          string(APPEND wave_dxil ".checker")
          list(APPEND wave_args -D RT_CHECKER=1)
        endif()
        if(variant MATCHES "^qualityglass(_checker)?$" AND NOT shade_DXR)
          foreach(phase RANGE 0 3)
            list(APPEND split_dxr_outputs "${wave_dxil}.${phase}.split")
            add_custom_command(OUTPUT "${wave_dxil}.${phase}.split"
            COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${wave_args} -DWF_TEST_SPLIT=1 -D WF_PHASE=${phase} -Fo "${wave_dxil}.${phase}.split" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
            DEPENDS shaders/pathtrace.hlsl shaders/path_wave.hlsli include/path_wave.inc include/path_receiver.inc include/shadow_grid.inc include/path_filter.inc include/path_model.inc include/adaptive_resolve.inc include/surface_optics.inc
              include/frame_moments.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc
              shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
          endforeach()
        endif()
        foreach(phase RANGE 0 2)
          list(APPEND path_outputs "${wave_dxil}.${phase}")
          add_custom_command(OUTPUT "${wave_dxil}.${phase}"
          COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${wave_args} -D WF_PHASE=${phase} -Fo "${wave_dxil}.${phase}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
          DEPENDS shaders/pathtrace.hlsl shaders/path_wave.hlsli include/path_wave.inc include/path_receiver.inc include/shadow_grid.inc include/path_filter.inc include/path_model.inc include/adaptive_resolve.inc include/surface_optics.inc
            include/frame_moments.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc
            shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
        endforeach()
      endforeach()
      # Separate opt-in target to avoid compiling the diagnostic variants on every build.
      foreach(lanes RANGE 1 5)
        foreach(phase RANGE 0 1)
          set(lane_args)
          if(lanes EQUAL 5)
            if(phase EQUAL 0)
              continue()
            endif()
            list(APPEND lane_args -enable-16bit-types)
          endif()
          set(lane_file "${DXR_SHADER}.wave.checker.lanes${lanes}.${phase}")
          list(APPEND lane_outputs "${lane_file}")
          add_custom_command(OUTPUT "${lane_file}"
            COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_PATH_WAVE=1 -D RT_NO_STATS=1
              ${lane_args} -D RT_CHECKER=1 -D WF_LANES=${lanes} -D WF_PHASE=${phase}
              -Fo "${lane_file}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
            DEPENDS shaders/studio_lanes.hlsli shaders/pathtrace.hlsl shaders/path_wave.hlsli include/path_wave.inc include/path_receiver.inc include/shadow_grid.inc
              include/path_filter.inc include/path_model.inc include/adaptive_resolve.inc include/surface_optics.inc
              include/frame_moments.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc
              include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc
              shaders/mirror_history.hlsli VERBATIM)
        endforeach()
      endforeach()
      add_custom_target(rt_studio_lanes DEPENDS ${lane_outputs})
      # Local studio variants. Phase 0 and 2 use the same native hair layout.
      foreach(layout IN ITEMS plain checker qualityglass qualityglass_checker qualityglasscounts qualityglasscounts_checker)
        set(prefix "${DXR_SHADER}.wave")
        set(args -D RT_PATH_WAVE=1 -D RT_NO_STATS=1)
        if(layout MATCHES "^qualityglass(_checker)?$")
          list(APPEND args ${shade_DXR} ${studio_guide_args} ${suffix_DXR})
        endif()
        if(layout MATCHES "^qualityglass")
          string(APPEND prefix ".qualityglass")
          list(APPEND args -D WF_RGB8=1 -D WF_CLEAR_SHADOW=1)
        endif()
        if(layout MATCHES "^qualityglasscounts")
          string(APPEND prefix ".counts")
          list(APPEND args -D WF_RESEARCH=1)
        endif()
        if(layout MATCHES "checker$")
          string(APPEND prefix ".checker")
          list(APPEND args -D RT_CHECKER=1)
        endif()
        foreach(key IN ITEMS h0 h2 t0 t1 t2 t3 b1 b2 b3 r1 r2 r3 r4 r5 r7 r8 r9 r10 d11 d12 r13 d14 r14 d15 r15 r16 r17 d18 l6 s4 s16 r19 r20 r23 a19 a20 a21 a22 a23 a24 r25 r26 r29 a25 a26 a27 a28 a29 a30 a31 a32 a33 a34 a35 a36 d36 a37 d37 a38 d38 a39 d39 a40 d40 a41 d41 a42 d42 a43 d43 a44 d44 a45 d45 a46 d46 a47 d47 a48 d48 a49 d49 a50 d50 a51 d51 r51 a52 d52 r52 a53 d53 r53 a54 d54 r54 a55 d55 r55 r31 r32 r33 d32 d33)
          if(layout MATCHES "^qualityglasscounts" AND NOT key MATCHES "^(a28|d55|a55|r55)$")
            continue()
          endif()
          if(NOT layout MATCHES "^qualityglass" AND key MATCHES "^([a]|r19|r20|r23|r25|r26|r29|r3[123]|d3[236789]|d4[0123456789]|d50|d5[12345]|r5[12345])")
            continue()
          endif()
          if(layout MATCHES "^qualityglass" AND NOT key MATCHES "^(h0|h2|t0|l6|r3|r7|r8|s4|s16|r19|r20|r23|a19|a20|a21|a22|a23|a24|r25|r26|r29|a25|a26|a27|a28|a29|a3[0123456789]|a4[0123456789]|a50|a5[12345]|r3[123]|d3[236789]|d4[0123456789]|d50|d5[12345]|r5[12345])$")
            continue()
          endif()
          string(SUBSTRING "${key}" 1 1 index)
          set(opts ${args})
          if(key MATCHES "^a")
            string(SUBSTRING "${key}" 1 -1 index)
            list(APPEND opts -D WF_PHASE=2 -D WF_ROUTE=${index} -D WF_ROWS=4)
          elseif(key MATCHES "^l")
            list(APPEND opts -D WF_PHASE=2 -D WF_ROUTE=6)
          elseif(key MATCHES "^s")
            string(SUBSTRING "${key}" 1 -1 rows)
            list(APPEND opts -D WF_PHASE=2 -D WF_ROWS=${rows})
          elseif(key MATCHES "^d")
            string(SUBSTRING "${key}" 1 -1 index)
            list(APPEND opts -D WF_PHASE=0 -D WF_ROUTE=${index})
          elseif(key MATCHES "^r")
            string(SUBSTRING "${key}" 1 -1 index)
            list(APPEND opts -D WF_PHASE=1 -D WF_ROUTE=${index})
          elseif(key MATCHES "^h")
            list(APPEND opts -D WF_PHASE=${index} -D WF_HAIR=1)
          else()
            list(APPEND opts -D WF_PHASE=1 -D WF_BOUNCE=${index})
            if(key MATCHES "^t")
              list(APPEND opts -D WF_LINK=1)
            endif()
          endif()
          list(APPEND path_outputs "${prefix}.${key}")
          add_custom_command(OUTPUT "${prefix}.${key}"
            COMMAND "${DXC_EXECUTABLE}" -T cs_6_5 -E main -O3 ${opts} -Fo "${prefix}.${key}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
            DEPENDS shaders/pathtrace.hlsl shaders/path_wave.hlsli include/path_wave.inc include/path_receiver.inc include/shadow_grid.inc include/path_filter.inc include/path_model.inc include/adaptive_resolve.inc include/surface_optics.inc include/frame_moments.inc include/paired_rr.inc include/active_queue.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
        endforeach()
      endforeach()
      # Keep the compute path buildable with older DXC releases.
      execute_process(COMMAND "${DXC_EXECUTABLE}" -help OUTPUT_VARIABLE rt_graph_profiles)
      if(rt_graph_profiles MATCHES "lib_6_8")
        foreach(graph_variant IN ITEMS plain checker)
          set(graph_path "${DXR_SHADER}.wave")
          set(graph_args "")
          if(graph_variant STREQUAL "checker")
            string(APPEND graph_path ".checker")
            set(graph_args -D RT_CHECKER=1)
          endif()
          list(APPEND path_outputs "${graph_path}.graph")
          add_custom_command(OUTPUT "${graph_path}.graph"
            COMMAND "${DXC_EXECUTABLE}" -T lib_6_8 -O3 -D RT_PATH_WAVE=1 -D RT_NO_STATS=1 -D WF_GRAPH=1 -D WF_PHASE=2 ${graph_args} -Fo "${graph_path}.graph" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
            DEPENDS shaders/pathtrace.hlsl shaders/path_wave.hlsli include/path_wave.inc include/path_receiver.inc include/shadow_grid.inc include/path_filter.inc include/path_model.inc include/adaptive_resolve.inc include/surface_optics.inc
            VERBATIM)
        endforeach()
      endif()
      if(split_dxr_outputs)
        add_custom_target(rt_split_material_dxr DEPENDS ${split_dxr_outputs})
      endif()
      add_custom_target(rt_path_wave_dxr DEPENDS ${path_outputs})
      add_dependencies(rt_dxr rt_path_wave_dxr)
      if(RT_BUILD_MATERIAL_SER)
        foreach(variant base checker)
          set(ser_output "${DXR_SHADER}.ser")
          set(ser_args -D RT_SER=1 -D RT_NO_STATS=1 -D RT_GI_STATIC=1)
          if(variant STREQUAL "checker")
            string(APPEND ser_output ".checker")
            list(APPEND ser_args -D RT_CHECKER=1)
          endif()
          add_custom_command(OUTPUT "${ser_output}"
            COMMAND "${DXC_EXECUTABLE}" -T lib_6_9 -HV 2021 -O3 ${ser_args} -Fo "${ser_output}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
            DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
        endforeach()
        add_custom_target(rt_material_dxr_ser DEPENDS "${DXR_SHADER}.ser" "${DXR_SHADER}.ser.checker")
        add_dependencies(rt_dxr rt_material_dxr_ser)
        if(RT_MATERIAL_SER_SDK_DIR)
          set(ser_native "${RT_MATERIAL_SER_SDK_DIR}/build/native")
          file(STRINGS "${ser_native}/include/d3d12.h" ser_version REGEX "^#define[ \t]+D3D12_SDK_VERSION[ \t]+")
          string(REGEX MATCH "[0-9][0-9][0-9]+" ser_version "${ser_version}")
          if(NOT ser_version OR NOT EXISTS "${ser_native}/bin/x64/D3D12Core.dll")
            message(FATAL_ERROR "Missing SDK version or x64 D3D12Core.dll")
          endif()
          target_compile_definitions(rt_dxr PRIVATE RT_MATERIAL_SER_SDK=${ser_version})
          add_custom_command(TARGET rt_dxr POST_BUILD
            COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:rt_dxr>/D3D12"
            COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ser_native}/bin/x64/D3D12Core.dll" "$<TARGET_FILE_DIR:rt_dxr>/D3D12")
        endif()
      endif()
      if(RT_AGILITY_SDK_DIR)
        set(RT_DXC_PREVIEW_EXECUTABLE "" CACHE FILEPATH "Agility 1.722-compatible DXC 1.10.2605.37-preview")
        if(RT_DXC_PREVIEW_EXECUTABLE)
          set(CLUSTER_SHADER "${CMAKE_CURRENT_BINARY_DIR}/pathtrace_cluster.dxil")
          add_custom_command(OUTPUT "${CLUSTER_SHADER}"
            COMMAND "${RT_DXC_PREVIEW_EXECUTABLE}" -T cs_6_10 -HV 2021 -E main -O3 -D RT_CLUSTERED=1 -Fo "${CLUSTER_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
            DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
          add_custom_command(OUTPUT "${CLUSTER_SHADER}.instances"
            COMMAND "${RT_DXC_PREVIEW_EXECUTABLE}" -T cs_6_5 -E main -O3 -Fo "${CLUSTER_SHADER}.instances" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/cluster_instances.hlsl"
            DEPENDS shaders/cluster_instances.hlsl VERBATIM)
          add_custom_command(OUTPUT "${CLUSTER_SHADER}.checker"
            COMMAND "${RT_DXC_PREVIEW_EXECUTABLE}" -T cs_6_10 -HV 2021 -E main -O3 -D RT_CLUSTERED=1 -D RT_CHECKER=1 -Fo "${CLUSTER_SHADER}.checker" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
            DEPENDS "${CLUSTER_SHADER}" include/area_mis_130.inc VERBATIM)
          foreach(suffix IN ITEMS ".positions" ".positions.checker" ".tri" ".tri.checker")
            set(flags -D RT_OBJECT_POSITIONS=1)
            if(suffix MATCHES "tri")
              set(flags -D RT_CLAS_TRIANGLES=1)
            endif()
            if(suffix MATCHES "checker")
              list(APPEND flags -D RT_CHECKER=1)
            endif()
            add_custom_command(OUTPUT "${CLUSTER_SHADER}${suffix}"
              COMMAND "${RT_DXC_PREVIEW_EXECUTABLE}" -T cs_6_10 -HV 2021 -E main -O3 -D RT_CLUSTERED=1 ${flags} -Fo "${CLUSTER_SHADER}${suffix}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
              DEPENDS "${CLUSTER_SHADER}" VERBATIM)
          endforeach()
          add_custom_command(OUTPUT "${CLUSTER_SHADER}.quant"
            COMMAND "${RT_DXC_PREVIEW_EXECUTABLE}" -T cs_6_5 -E main -O3 -Fo "${CLUSTER_SHADER}.quant" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/cluster_quantize.hlsl"
            DEPENDS shaders/cluster_quantize.hlsl VERBATIM)
          add_custom_command(OUTPUT "${CLUSTER_SHADER}.device"
            COMMAND "${RT_DXC_PREVIEW_EXECUTABLE}" -T cs_6_5 -E main -O3 -D RT_DEVICE_CLAS=1 -Fo "${CLUSTER_SHADER}.device" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/cluster_quantize.hlsl"
            DEPENDS shaders/cluster_quantize.hlsl VERBATIM)
          set(clas_variants "")
          set(packet_variants "")
          foreach(packet IN ITEMS raystage raypack raylocal rayboth nilefast nilelight nilepair nileprotect nile tail nileguard wavefilter dual collab penumbra ranked combined)
            list(APPEND packet_variants ".${packet}" ".${packet}.checker" ".tri.${packet}" ".tri.${packet}.checker")
          endforeach()
          foreach(suffix IN ITEMS ${packet_variants} ".glass" ".glass.checker" ".tri.glass" ".tri.glass.checker" ".srdh" ".srdh.checker" ".tri.srdh" ".tri.srdh.checker" ".recent" ".recent.checker" ".tri.recent" ".tri.recent.checker" ".cross" ".cross.checker" ".tri.cross" ".tri.cross.checker" ".predict" ".predict.checker" ".tri.predict" ".tri.predict.checker" ".material" ".material.checker" ".tri.material" ".tri.material.checker" ".order" ".order.checker" ".tri.order" ".tri.order.checker" ".tri.stf.checker" ".tri.order.stf.checker")
            set(defs "")
            foreach(feature IN ITEMS tri order checker stf material cross predict srdh recent glass collab penumbra ranked combined wavefilter dual nile tail ray)
              if(suffix MATCHES "${feature}")
                if(feature STREQUAL "tri")
                  list(APPEND defs -D RT_CLAS_TRIANGLES=1)
                elseif(feature STREQUAL "checker")
                  list(APPEND defs -D RT_CHECKER=1)
                elseif(feature STREQUAL "ray")
                  list(APPEND defs -D RT_NILE_ALL=1)
                  if(suffix MATCHES "ray(stage|both)")
                    list(APPEND defs -D RT_RAY_STAGE=1)
                  endif()
                  if(suffix MATCHES "ray(pack|both)")
                    list(APPEND defs -D RT_RAY_PACK=1)
                  endif()
                  if(suffix MATCHES "ray(local|both)")
                    list(APPEND defs -D RT_RAY_LOCAL=1)
                  endif()
                elseif(feature STREQUAL "nile")
                  list(APPEND defs -D RT_NILE_ALL=1)
                  if(suffix MATCHES "nile(pair|protect|fast|light)")
                    list(APPEND defs -D RT_NILE_PAIR=1)
                  endif()
                  if(suffix MATCHES "nile(fast|light)")
                    list(APPEND defs -D RT_NILE_FAST=1)
                  endif()
                  if(suffix MATCHES "nilelight")
                    list(APPEND defs -D RT_INDIRECT_TAIL=1 -D RT_LIGHT_SHOULDER=1)
                  endif()
                  if(suffix MATCHES "nileprotect")
                    list(APPEND defs -D RT_KEEP_BRIGHT=1)
                  endif()
                  if(suffix MATCHES "nile(guard|protect)")
                    list(APPEND defs -D RT_INDIRECT_TAIL=1)
                  endif()
                elseif(feature STREQUAL "tail")
                  list(APPEND defs -D RT_INDIRECT_TAIL=1)
                elseif(feature STREQUAL "wavefilter")
                  list(APPEND defs -D RT_WAVE_FILTER=1)
                elseif(feature STREQUAL "dual")
                  list(APPEND defs -D RT_SRDH=2 -D RT_DUAL_FACE=1)
                elseif(feature STREQUAL "collab")
                  list(APPEND defs -D RT_COLLAB=1)
                elseif(feature STREQUAL "penumbra")
                  list(APPEND defs -D RT_SRDH=1 -D RT_PENUMBRA=1)
                elseif(feature STREQUAL "ranked" OR feature STREQUAL "combined")
                  list(APPEND defs -D RT_SRDH=2 -D RT_PENUMBRA=1)
                  if(feature STREQUAL "combined")
                    list(APPEND defs -D RT_COLLAB=1)
                  endif()
                elseif(feature STREQUAL "glass")
                  list(APPEND defs -D RT_FRESNEL150=1)
                elseif(feature STREQUAL "srdh")
                  list(APPEND defs -D RT_SRDH=2)
                elseif(feature STREQUAL "recent")
                  list(APPEND defs -D RT_SRDH=1)
                elseif(feature STREQUAL "cross")
                  list(APPEND defs -D RT_CROSS_TILE=1)
                elseif(feature STREQUAL "predict")
                  list(APPEND defs -D RT_CROSS_TILE=2)
                elseif(feature STREQUAL "material")
                  list(APPEND defs -D RT_CLAS_ORDER=1 -D RT_MATERIAL_ORDER=1)
                elseif(feature STREQUAL "order")
                  list(APPEND defs -D RT_CLAS_ORDER=1)
                else()
                  list(APPEND defs -D RT_CLAS_STF=1)
                endif()
              endif()
            endforeach()
            add_custom_command(OUTPUT "${CLUSTER_SHADER}${suffix}"
              COMMAND "${RT_DXC_PREVIEW_EXECUTABLE}" -T cs_6_10 -HV 2021 -E main -O3 -D RT_CLUSTERED=1 ${defs} -Fo "${CLUSTER_SHADER}${suffix}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
              DEPENDS "${CLUSTER_SHADER}" shaders/stochastic_albedo.hlsli include/cross_tile.inc include/nile_bounce.inc include/nile_columns.inc include/shadow_witness.inc include/fresnel150.inc VERBATIM)
            list(APPEND clas_variants "${CLUSTER_SHADER}${suffix}")
          endforeach()
          foreach(suffix IN ITEMS ".atrous" ".atrous.tile")
            set(defs "")
            if(suffix MATCHES "tile")
              set(defs -D RT_TILE=1)
            endif()
            add_custom_command(OUTPUT "${CLUSTER_SHADER}${suffix}"
              COMMAND "${RT_DXC_PREVIEW_EXECUTABLE}" -T cs_6_5 -E main -O3 ${defs} -Fo "${CLUSTER_SHADER}${suffix}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/clas_atrous.hlsl"
              DEPENDS shaders/clas_atrous.hlsl VERBATIM)
            list(APPEND clas_variants "${CLUSTER_SHADER}${suffix}")
          endforeach()
          add_custom_target(dxr_cluster_shader DEPENDS ${clas_variants} "${CLUSTER_SHADER}.tri" "${CLUSTER_SHADER}.tri.checker" "${CLUSTER_SHADER}.device" "${CLUSTER_SHADER}.quant" "${CLUSTER_SHADER}.positions" "${CLUSTER_SHADER}.positions.checker" "${CLUSTER_SHADER}" "${CLUSTER_SHADER}.instances" "${CLUSTER_SHADER}.checker")
          set(SER_SHADER "${CMAKE_CURRENT_BINARY_DIR}/raygen.dxil")
          add_custom_command(OUTPUT "${SER_SHADER}"
            COMMAND "${RT_DXC_PREVIEW_EXECUTABLE}" -T lib_6_9 -HV 2021 -O3 -D RT_SER=1 -Fo "${SER_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
            DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
          add_custom_target(dxr_ser_shader DEPENDS "${SER_SHADER}")
          add_executable(rt_dxr_agility src/dxr.cpp src/agility_exports.cpp)
          enable_gpu_allocator(rt_dxr_agility)
          target_include_directories(rt_dxr_agility BEFORE PRIVATE "${RT_AGILITY_INCLUDE}")
          target_link_libraries(rt_dxr_agility PRIVATE rtcore d3d12 dxgi dxguid)
          target_compile_definitions(rt_dxr_agility PRIVATE RT_AGILITY_PREVIEW=1 RT_DXR_HAS_TIER_12=1 RT_FILTER_PATH="${MIRROR_FILTER}" RT_SER_SHADER_PATH="${SER_SHADER}"
            RT_VOLUME_SHADER_PATH="${VOLUME_SHADER}" RT_DXR_SHADER_PATH="${DXR_SHADER}" RT_SPECIAL_SHADER_PATH="${SPECIAL_SHADER}" RT_CLUSTER_SHADER_PATH="${CLUSTER_SHADER}"
            RT_WAVEFRONT_GENERATE_SHADER_PATH="${WAVEFRONT_GENERATE_SHADER}" RT_WAVEFRONT_INTERSECT_SHADER_PATH="${WAVEFRONT_INTERSECT_SHADER}"
            RT_WAVEFRONT_COMPACT_GENERATE_SHADER_PATH="${WAVEFRONT_COMPACT_GENERATE_SHADER}" RT_WAVEFRONT_COMPACT_INTERSECT_SHADER_PATH="${WAVEFRONT_COMPACT_INTERSECT_SHADER}"
            RT_WAVEFRONT_COMPACT_SHADE_SHADER_PATH="${WAVEFRONT_COMPACT_SHADE_SHADER}"
            RT_WAVEFRONT_BOUNCE_INTERSECT_SHADER_PATH="${WAVEFRONT_BOUNCE_INTERSECT_SHADER}" RT_WAVEFRONT_BOUNCE_SHADE_SHADER_PATH="${WAVEFRONT_BOUNCE_SHADE_SHADER}"
            RT_WAVEFRONT_TRANSPORT_INTERSECT_SHADER_PATH="${WAVEFRONT_TRANSPORT_INTERSECT_SHADER}" RT_WAVEFRONT_TRANSPORT_GROUPED_INTERSECT_SHADER_PATH="${WAVEFRONT_TRANSPORT_GROUPED_INTERSECT_SHADER}" RT_WAVEFRONT_TRANSPORT_SHADE_SHADER_PATH="${WAVEFRONT_TRANSPORT_SHADE_SHADER}" RT_WAVEFRONT_TRANSPORT_DEPTH3_SHADE_SHADER_PATH="${WAVEFRONT_TRANSPORT_DEPTH3_SHADE_SHADER}" RT_WAVEFRONT_TRANSPORT_SECOND_SHADE_SHADER_PATH="${WAVEFRONT_TRANSPORT_SECOND_SHADE_SHADER}" RT_WAVEFRONT_TRANSPORT_DISPATCH_ARGS_SHADER_PATH="${WAVEFRONT_TRANSPORT_DISPATCH_ARGS_SHADER}")
          add_dependencies(rt_dxr_agility dxr_shader dxr_cluster_shader dxr_ser_shader dxr_volume)
          if(RT_OMM_DXC_DIR AND EXISTS "${RT_OMM_DXC_DIR}/bin/x64/dxc.exe")
            set(OMM_RENDER_SHADER "${CMAKE_CURRENT_BINARY_DIR}/pathtrace_omm.dxil")
            set(ALPHA_RENDER_SHADER "${CMAKE_CURRENT_BINARY_DIR}/pathtrace_alpha.dxil")
            set(OMM_ALPHA_RENDER_SHADER "${CMAKE_CURRENT_BINARY_DIR}/pathtrace_omm_alpha.dxil")
            add_custom_command(OUTPUT "${OMM_RENDER_SHADER}"
              COMMAND "${RT_OMM_DXC_DIR}/bin/x64/dxc.exe" -T cs_6_9 -HV 2021 -E main -O3 -D RT_OMM=1
                -Fo "${OMM_RENDER_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
              DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h
                include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
            add_custom_command(OUTPUT "${ALPHA_RENDER_SHADER}"
              COMMAND "${RT_OMM_DXC_DIR}/bin/x64/dxc.exe" -T cs_6_9 -HV 2021 -E main -O3 -D RT_ALPHA_CUTOUT=1
                -Fo "${ALPHA_RENDER_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
              DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h
                include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
            add_custom_command(OUTPUT "${OMM_ALPHA_RENDER_SHADER}"
              COMMAND "${RT_OMM_DXC_DIR}/bin/x64/dxc.exe" -T cs_6_9 -HV 2021 -E main -O3 -D RT_OMM=1 -D RT_ALPHA_CUTOUT=1
                -Fo "${OMM_ALPHA_RENDER_SHADER}" "${CMAKE_CURRENT_SOURCE_DIR}/shaders/pathtrace.hlsl"
              DEPENDS shaders/pathtrace.hlsl include/surface_optics.inc include/frame_moments.inc include/active_queue.inc include/adaptive_resolve.inc include/paired_rr.inc include/lod_error.inc include/shadow_witness.inc include/felt_fit.inc shaders/light_tree.hlsli include/camera2d.h
                include/path_directions.inc shaders/mirror_history.hlsli VERBATIM)
            add_custom_target(dxr_omm_shader DEPENDS "${OMM_RENDER_SHADER}" "${ALPHA_RENDER_SHADER}" "${OMM_ALPHA_RENDER_SHADER}")
            add_dependencies(rt_dxr_agility dxr_omm_shader)
            target_compile_definitions(rt_dxr_agility PRIVATE RT_OMM_DXR=1 RT_OMM_SHADER_PATH="${OMM_RENDER_SHADER}"
              RT_ALPHA_SHADER_PATH="${ALPHA_RENDER_SHADER}" RT_OMM_ALPHA_SHADER_PATH="${OMM_ALPHA_RENDER_SHADER}")
          else()
            target_compile_definitions(rt_dxr_agility PRIVATE RT_ALPHA_SHADER_PATH="${ALPHA_SHADER}")
          endif()
          rt_deploy_agility(rt_dxr_agility)
        else()
          message(STATUS "Set RT_DXC_PREVIEW_EXECUTABLE to build the DXR 2.0 clustered renderer")
        endif()
      endif()
    else()
      message(STATUS "dxc not found; DXR target disabled")
    endif()
  endif()
endif()
include(CTest)
if(BUILD_TESTING)
  add_executable(rt_room_connection_tests tests/room_connections.cpp)
  target_link_libraries(rt_room_connection_tests PRIVATE rtcore)
  add_test(NAME room_connections COMMAND rt_room_connection_tests)
  add_executable(rt_room_beam_tests tests/room_beams.cpp)
  target_link_libraries(rt_room_beam_tests PRIVATE rtcore)
  add_test(NAME room_beams COMMAND rt_room_beam_tests)
  add_executable(rt_room_panel_tests tests/room_panels.cpp)
  add_test(NAME room_panels COMMAND rt_room_panel_tests)
  add_executable(rt_linking_visibility_tests tests/linking_visibility_modes.cpp)
  target_link_libraries(rt_linking_visibility_tests PRIVATE rtcore)
  add_test(NAME linking_visibility COMMAND rt_linking_visibility_tests)
  add_test(NAME stochastic_texture_probe COMMAND rt_stochastic_texture_probe 5000 2801)
  foreach(probe framegraph normal_cone portal_pvs ray_prediction screen_reflection shadow_split_renderer hit_update_renderer)
    add_test(NAME game_${probe}_probe COMMAND rt_game_${probe}_probe)
  endforeach()
  add_test(NAME game_shadow_split_direct_image COMMAND rt_game_shadow_split_direct_image
    "${CMAKE_CURRENT_SOURCE_DIR}/scenes/cornell.rt")
  add_test(NAME game_portal_pvs_scene_probe COMMAND rt_game_portal_pvs_scene_probe)
  add_test(NAME game_screen_reflection_renderer_probe COMMAND rt_game_screen_reflection_renderer_probe)
  add_test(NAME game_surfel_3d_probe COMMAND rt_game_surfel_3d_probe)
  add_executable(rt_environment_distribution_tests tests/environment_distribution_standalone.cpp)
  target_include_directories(rt_environment_distribution_tests PRIVATE include)
  add_test(NAME environment_distribution COMMAND rt_environment_distribution_tests)
  add_executable(rt_stochastic_albedo_tests tests/stochastic_albedo.cpp)
  target_link_libraries(rt_stochastic_albedo_tests PRIVATE rtcore)
  add_test(NAME stochastic_albedo_math COMMAND rt_stochastic_albedo_tests)
  add_test(NAME beam_scene_cornell COMMAND rt_beam_scene_probe
    "${CMAKE_CURRENT_SOURCE_DIR}/scenes/cornell.rt" --median 211)
  add_test(NAME beam_scene_solids COMMAND rt_beam_scene_probe
    "${CMAKE_CURRENT_SOURCE_DIR}/scenes/solids.rt" --fallback 307)
  add_executable(rt_sobol_packet_tests tests/sobol_packet.cpp)
  target_link_libraries(rt_sobol_packet_tests PRIVATE rtcore)
  add_test(NAME sobol_packet COMMAND rt_sobol_packet_tests)
  add_executable(rt_worker_tests tests/frame_workers.cpp)
  target_include_directories(rt_worker_tests PRIVATE include)
  target_link_libraries(rt_worker_tests PRIVATE Threads::Threads)
  add_test(NAME frame_workers COMMAND rt_worker_tests)
  set_tests_properties(frame_workers PROPERTIES TIMEOUT 30)
  find_package(Vulkan QUIET)
  if(TARGET Vulkan::Vulkan)
    add_executable(rt_vk_dwivedi EXCLUDE_FROM_ALL experiments/renderer-performance/vk_dwivedi.cpp)
    target_link_libraries(rt_vk_dwivedi PRIVATE rtcore Vulkan::Vulkan)
    add_executable(rt_vk_light_cut EXCLUDE_FROM_ALL experiments/renderer-performance/vk_light_cut.cpp)
    target_link_libraries(rt_vk_light_cut PRIVATE Vulkan::Vulkan)
    add_executable(rt_vk_multi_hit EXCLUDE_FROM_ALL experiments/renderer-performance/vk_multi_hit.cpp)
    target_link_libraries(rt_vk_multi_hit PRIVATE rtcore Vulkan::Vulkan)
  endif()
  add_executable(rt_dwivedi EXCLUDE_FROM_ALL experiments/renderer-performance/dwivedi.cpp)
  target_link_libraries(rt_dwivedi PRIVATE rtcore)
  add_executable(rt_learned_light_cut EXCLUDE_FROM_ALL experiments/renderer-performance/learned_light_cut.cpp)
  target_link_libraries(rt_learned_light_cut PRIVATE rtcore)
  add_executable(rt_pixel_hit EXCLUDE_FROM_ALL experiments/renderer-performance/pixel_hit.cpp)
  target_link_libraries(rt_pixel_hit PRIVATE rtcore)
  add_executable(rt_multi_hit_probe EXCLUDE_FROM_ALL experiments/renderer-performance/multi_hit.cpp)
  target_link_libraries(rt_multi_hit_probe PRIVATE rtcore)
  add_executable(rt_light_tree tests/light_tree.cpp)
  target_link_libraries(rt_light_tree PRIVATE rtcore)
  add_test(NAME light_tree COMMAND rt_light_tree)
  add_executable(rt_bvh_tests tests/bvh15.cpp)
  target_link_libraries(rt_bvh_tests PRIVATE rtcore)
  add_test(NAME bvh15 COMMAND rt_bvh_tests)
  add_executable(rt_bvh_core_tests tests/bvh_core.cpp)
  target_link_libraries(rt_bvh_core_tests PRIVATE rtcore)
  add_test(NAME bvh_core COMMAND rt_bvh_core_tests)
  add_executable(rt_bvh_build_tests tests/bvh_build.cpp)
  target_link_libraries(rt_bvh_build_tests PRIVATE rtcore)
  add_test(NAME bvh_build COMMAND rt_bvh_build_tests)
  add_executable(rt_dxr_geometry_tests tests/dxr_geometry.cpp)
  target_link_libraries(rt_dxr_geometry_tests PRIVATE rtcore)
  add_test(NAME dxr_geometry COMMAND rt_dxr_geometry_tests)
  add_executable(rt_interval_tests tests/interval8.cpp)
  target_link_libraries(rt_interval_tests PRIVATE rtcore)
  add_test(NAME interval8 COMMAND rt_interval_tests)
  add_executable(rt_medium_slab tests/medium_slab.cpp)
  target_link_libraries(rt_medium_slab PRIVATE rtcore)
  add_test(NAME rt_medium_slab COMMAND rt_medium_slab)
  add_executable(rt_tests tests/rt_tests.cpp)
  target_link_libraries(rt_tests PRIVATE rtcore)
  add_test(NAME rt_tests COMMAND rt_tests "${CMAKE_CURRENT_SOURCE_DIR}/scenes/rough.rt")
  add_executable(rt_obj_tests tests/obj_loader.cpp)
  target_link_libraries(rt_obj_tests PRIVATE rtcore)
  add_test(NAME obj_loader COMMAND rt_obj_tests)
  add_executable(rt_refit_tests tests/bvh_refit.cpp)
  target_link_libraries(rt_refit_tests PRIVATE rtcore)
  add_test(NAME bvh_refit COMMAND rt_refit_tests)
  add_executable(rt_solid_tests tests/scene_solids.cpp)
  target_link_libraries(rt_solid_tests PRIVATE rtcore)
  add_test(NAME scene_solids COMMAND rt_solid_tests)
  add_test(NAME example_solids COMMAND rt_solid_tests "${CMAKE_CURRENT_SOURCE_DIR}/scenes/solids.rt")
  add_executable(rt_dof_tests tests/dof.cpp)
  target_link_libraries(rt_dof_tests PRIVATE rtcore)
  add_test(NAME dof COMMAND rt_dof_tests)
  add_executable(rt_emissive_mesh_tests tests/emissive_mesh.cpp)
  target_link_libraries(rt_emissive_mesh_tests PRIVATE rtcore)
  add_test(NAME emissive_mesh COMMAND rt_emissive_mesh_tests)
  add_executable(rt_spectral_tests tests/spectral.cpp)
  target_link_libraries(rt_spectral_tests PRIVATE rtcore)
  add_test(NAME spectral COMMAND rt_spectral_tests)
  find_package(Python3 COMPONENTS Interpreter QUIET)
  option(RT_TEST_DXR "Run DXR hardware integration tests on a compatible adapter" OFF)
  if(Python3_Interpreter_FOUND)
    add_test(NAME desk_lux COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/desk_lux.py" "$<TARGET_FILE:rt_lux>")
    add_test(NAME light_mix_compose COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/light_mix_compose.py")
    add_test(NAME denoise_aov_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/denoise_aov_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME render_region_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/render_region_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME select_cpu_traversal COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/select_cpu_traversal.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME light_mix_render COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/light_mix_render.py" "$<TARGET_FILE:rt_light_mix>" "$<TARGET_FILE:rt_render>")
    add_test(NAME light_mix_environment_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/light_mix_environment.py" "$<TARGET_FILE:rt_light_mix>")
    add_test(NAME light_mix_env_nee_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/light_mix_env_nee.py" "$<TARGET_FILE:rt_light_mix>")
    add_test(NAME light_mix_photometry_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/light_mix_photometry.py" "$<TARGET_FILE:rt_light_mix>" "$<TARGET_FILE:rt_render>")
    add_test(NAME light_mix_many_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/light_mix_many.py" "$<TARGET_FILE:rt_light_mix>" --direct-renderer "$<TARGET_FILE:rt_render>")
    add_test(NAME linking_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/linking_cli.py" "$<TARGET_FILE:rt_render>"
      --light-mix "$<TARGET_FILE:rt_light_mix>" --compose "${CMAKE_CURRENT_SOURCE_DIR}/tools/light_mix_compose.py")
    add_test(NAME stochastic_albedo_render COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/stochastic_albedo_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME stochastic_normal_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/stochastic_normal.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME environment_nee COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/environment_nee_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME environment_nee_mitsuba COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/environment_nee_mitsuba.py" "$<TARGET_FILE:rt_render>")
    set_tests_properties(environment_nee_mitsuba PROPERTIES SKIP_RETURN_CODE 77)
    add_test(NAME motion_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/motion_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME turntable_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/turntable_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME aov_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/aov_cli.py" "$<TARGET_FILE:rt_aov>")
    add_test(NAME aov_region_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/aov_region_cli.py" "$<TARGET_FILE:rt_aov>")
    add_test(NAME check_rt_scene_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/check_rt_scene_cli.py")
    add_test(NAME rt_scene_manifest_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/rt_scene_manifest_cli.py")
    add_test(NAME rt_scene_package_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/rt_scene_package_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME render_queue_resume_assets_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/render_queue_resume_assets_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME scene_include_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/scene_include_cli.py" "$<TARGET_FILE:rt_render>")
    if(Python3_VERSION VERSION_GREATER_EQUAL "3.10")
      add_test(NAME transport_multigrid_probe COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/transport_multigrid_probe.py")
      add_test(NAME lowrank_transport_probe COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/lowrank_transport_probe.py")
      add_test(NAME scene_transport_matrix COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/scene_transport_matrix.py" "$<TARGET_FILE:rt_scene_transport_matrix>")
      add_test(NAME aesthetic_research COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/aesthetic_research.py")
      add_test(NAME scene_include_reference COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/scene_include_reference.py")
      add_test(NAME image_to_pfm_cli COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/image_to_pfm_cli.py")
      add_test(NAME texture_input_cpu COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/texture_input_cli.py" "$<TARGET_FILE:rt_render>")
      set_tests_properties(aesthetic_research PROPERTIES WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}")
      add_test(NAME preview_cli COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/preview_cli.py")
      add_test(NAME export_exr_cli COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/export_exr_cli.py")
      add_test(NAME preview_aov_cli COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/preview_aov_cli.py" "$<TARGET_FILE:rt_aov>")
      add_test(NAME id_matte_cli COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/id_matte_cli.py" "$<TARGET_FILE:rt_aov>")
      add_test(NAME merge_films_cli COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/merge_films_cli.py")
      add_test(NAME progressive_cli COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/progressive_cli.py" "$<TARGET_FILE:rt_render>")
      add_test(NAME sequence_png_cli COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/sequence_png_cli.py")
      add_test(NAME scene_parity_cli COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/scene_parity_cli.py" "$<TARGET_FILE:rt_render>")
      set_tests_properties(texture_input_cpu image_to_pfm_cli scene_include_reference aesthetic_research transport_multigrid_probe lowrank_transport_probe scene_transport_matrix preview_cli export_exr_cli preview_aov_cli id_matte_cli
        merge_films_cli progressive_cli sequence_png_cli scene_parity_cli PROPERTIES SKIP_RETURN_CODE 77)
    endif()
    add_test(NAME ply_to_rt_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/ply_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME stl_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/stl_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME off_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/off_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME vtk_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/vtk_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME dxf_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/dxf_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME vrml_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/vrml_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME gts_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/gts_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME medit_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/medit_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME nff_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/nff_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME three_mf_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/three_mf_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME obj_mtl_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/obj_mtl_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    set_tests_properties(obj_mtl_to_rt_cpu PROPERTIES SKIP_RETURN_CODE 77)
    add_test(NAME mitsuba_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/mitsuba_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME gltf_to_rt_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/gltf_to_rt_cli.py" "$<TARGET_FILE:rt_render>")
    set_tests_properties(gltf_to_rt_cpu PROPERTIES SKIP_RETURN_CODE 77)
    add_test(NAME gltf_textured_metal_mix_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/gltf_textured_metal_mix.py" "$<TARGET_FILE:rt_light_mix>")
    set_tests_properties(gltf_textured_metal_mix_cpu PROPERTIES SKIP_RETURN_CODE 77)
    add_test(NAME solid_emitters_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/solid_emitters_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME core_geometry_cpu COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/core_geometry_cli.py" "$<TARGET_FILE:rt_render>")
    add_test(NAME spectral_cli COMMAND "${Python3_EXECUTABLE}"
      "${CMAKE_CURRENT_SOURCE_DIR}/tests/spectral_cli.py" "$<TARGET_FILE:rt_render>")
    if(Python3_VERSION VERSION_GREATER_EQUAL "3.10")
      add_test(NAME spectral_math COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_spectral_math.py")
      set_tests_properties(spectral_math PROPERTIES SKIP_RETURN_CODE 77)
    endif()
    if(RT_TEST_DXR AND TARGET rt_dxr)
      add_test(NAME stl_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/stl_to_rt_cli.py" "$<TARGET_FILE:rt_render>" "$<TARGET_FILE:rt_dxr>")
      add_test(NAME off_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/off_to_rt_cli.py" "$<TARGET_FILE:rt_render>" "$<TARGET_FILE:rt_dxr>")
      add_test(NAME vtk_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/vtk_to_rt_cli.py" "$<TARGET_FILE:rt_render>" "$<TARGET_FILE:rt_dxr>")
      add_test(NAME dxf_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/dxf_to_rt_cli.py" "$<TARGET_FILE:rt_render>" "$<TARGET_FILE:rt_dxr>")
      add_test(NAME vrml_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/vrml_to_rt_cli.py" "$<TARGET_FILE:rt_render>" "$<TARGET_FILE:rt_dxr>")
      add_test(NAME gts_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/gts_to_rt_cli.py" "$<TARGET_FILE:rt_render>" "$<TARGET_FILE:rt_dxr>")
      add_test(NAME medit_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/medit_to_rt_cli.py" "$<TARGET_FILE:rt_render>" "$<TARGET_FILE:rt_dxr>")
      add_test(NAME nff_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/nff_to_rt_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      add_test(NAME three_mf_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/three_mf_to_rt_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      add_test(NAME obj_mtl_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/obj_mtl_to_rt_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      add_test(NAME mitsuba_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/mitsuba_to_rt_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      add_test(NAME gltf_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/gltf_to_rt_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      add_test(NAME gltf_textured_metal_mix_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/gltf_textured_metal_mix.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      set_tests_properties(gltf_textured_metal_mix_dxr PROPERTIES RESOURCE_LOCK dxr SKIP_RETURN_CODE 77)
      set_tests_properties(stl_to_rt_dxr off_to_rt_dxr vtk_to_rt_dxr dxf_to_rt_dxr vrml_to_rt_dxr gts_to_rt_dxr medit_to_rt_dxr nff_to_rt_dxr three_mf_to_rt_dxr obj_mtl_to_rt_dxr mitsuba_to_rt_dxr gltf_to_rt_dxr PROPERTIES RESOURCE_LOCK dxr)
      set_tests_properties(gltf_to_rt_dxr obj_mtl_to_rt_dxr PROPERTIES SKIP_RETURN_CODE 77)
      add_test(NAME ply_to_rt_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/ply_to_rt_cli.py" "$<TARGET_FILE:rt_render>" "$<TARGET_FILE:rt_dxr>" "$<TARGET_FILE:rt_aov>")
      set_tests_properties(ply_to_rt_dxr PROPERTIES RESOURCE_LOCK dxr)
      if(Python3_VERSION VERSION_GREATER_EQUAL "3.10")
        add_test(NAME texture_input_dxr COMMAND "${Python3_EXECUTABLE}"
          "${CMAKE_CURRENT_SOURCE_DIR}/tests/texture_input_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr)
        set_tests_properties(texture_input_dxr PROPERTIES SKIP_RETURN_CODE 77 RESOURCE_LOCK dxr)
      endif()
      add_test(NAME stochastic_albedo_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/stochastic_albedo_dxr.py" "$<TARGET_FILE:rt_dxr>")
      set_tests_properties(stochastic_albedo_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME stochastic_normal_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/stochastic_normal.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      set_tests_properties(stochastic_normal_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME linking_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/linking_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr
        --light-mix "$<TARGET_FILE:rt_dxr>" --compose "${CMAKE_CURRENT_SOURCE_DIR}/tools/light_mix_compose.py")
      set_tests_properties(linking_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME denoise_aov_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/denoise_aov_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      set_tests_properties(denoise_aov_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME light_mix_environment_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/light_mix_environment.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      set_tests_properties(light_mix_environment_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME light_mix_env_nee_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/light_mix_env_nee.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      set_tests_properties(light_mix_env_nee_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME select_dxr_geometry COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/select_dxr_geometry.py" "$<TARGET_FILE:rt_dxr>")
      set_tests_properties(select_dxr_geometry PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME dxr_environment_nee_reference COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/dxr_environment_nee_reference.py" "$<TARGET_FILE:rt_dxr>" "$<TARGET_FILE:rt_render>")
      set_tests_properties(dxr_environment_nee_reference PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME environment_uniform_share COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/environment_uniform_share.py" "$<TARGET_FILE:rt_render>" "$<TARGET_FILE:rt_light_mix>" "$<TARGET_FILE:rt_dxr>")
      set_tests_properties(environment_uniform_share PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME light_mix_photometry_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/light_mix_photometry.py" "$<TARGET_FILE:rt_dxr>" "$<TARGET_FILE:rt_dxr>" --dxr)
      set_tests_properties(light_mix_photometry_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME light_mix_many_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/light_mix_many.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      set_tests_properties(light_mix_many_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME linking_sequence_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/linking_sequence_dxr.py" "$<TARGET_FILE:rt_dxr>")
      set_tests_properties(linking_sequence_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME scene_include_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/scene_include_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      set_tests_properties(scene_include_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME stream_geometry_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/stream_geometry_cli.py" "$<TARGET_FILE:rt_dxr>")
      add_test(NAME solid_emitters_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/solid_emitters_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      set_tests_properties(stream_geometry_dxr solid_emitters_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME core_geometry_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/core_geometry_cli.py" "$<TARGET_FILE:rt_dxr>" --dxr)
      set_tests_properties(core_geometry_dxr PROPERTIES RESOURCE_LOCK dxr)
      add_test(NAME spectral_dxr COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/spectral_cli.py" "$<TARGET_FILE:rt_dxr>")
      set_tests_properties(spectral_dxr PROPERTIES RESOURCE_LOCK dxr)
    endif()
  endif()
  add_executable(rt_environment_tests tests/environment.cpp)
  target_link_libraries(rt_environment_tests PRIVATE rtcore)
  add_test(NAME environment COMMAND rt_environment_tests)
  add_executable(rt_obj_materials_tests tests/obj_materials.cpp)
  target_link_libraries(rt_obj_materials_tests PRIVATE rtcore)
  add_test(NAME obj_materials COMMAND rt_obj_materials_tests)
  add_executable(rt_quality_policy_tests tests/quality_policy.cpp)
  target_link_libraries(rt_quality_policy_tests PRIVATE rtcore)
  add_test(NAME quality_policy COMMAND rt_quality_policy_tests)
endif()

add_executable(rt_history src/history.cpp)
target_link_libraries(rt_history PRIVATE rtcore)
add_executable(rt_restir_di_cpu_probe tools/restir_di_cpu_probe.cpp)
target_link_libraries(rt_restir_di_cpu_probe PRIVATE rtcore)
add_executable(rt_spectral_bands_probe EXCLUDE_FROM_ALL tools/spectral_bands_probe.cpp)
target_link_libraries(rt_spectral_bands_probe PRIVATE rtcore)
add_executable(rt_visibility_cv_probe EXCLUDE_FROM_ALL tools/visibility_cv_probe.cpp)
target_link_libraries(rt_visibility_cv_probe PRIVATE rtcore)
add_executable(rt_ray_cone_probe EXCLUDE_FROM_ALL tools/ray_cone_probe.cpp)
target_link_libraries(rt_ray_cone_probe PRIVATE rtcore)
add_executable(rt_depth_snapshot_probe tools/depth_snapshot_probe.cpp)
target_link_libraries(rt_depth_snapshot_probe PRIVATE rtcore)
if(BUILD_TESTING)
  add_test(NAME depth_snapshot COMMAND rt_depth_snapshot_probe
    "${CMAKE_CURRENT_SOURCE_DIR}/scenes/cornell.rt"
    "${CMAKE_CURRENT_BINARY_DIR}/depth_snapshot_test.pfm" verify 7401 2 2 2)
endif()
add_executable(rt_multilight src/multilight.cpp)
target_link_libraries(rt_multilight PRIVATE rtcore)
add_executable(rt_grid_transport src/grid_transport.cpp)
if(BUILD_TESTING)
  add_test(NAME grid_transport COMMAND rt_grid_transport)
endif()
add_executable(rt_indirect_cv src/indirect_cv.cpp)
target_link_libraries(rt_indirect_cv PRIVATE rtcore)
if(BUILD_TESTING)
  add_executable(rt_grid_rays tests/grid_rays.cpp)
  target_link_libraries(rt_grid_rays PRIVATE rtcore)
  add_test(NAME grid_rays COMMAND rt_grid_rays)
endif()
# Separate binary keeps replay hooks out of normal renderer measurements.
add_executable(rt_replay src/main.cpp src/rt.cpp src/cpu_primary.cpp src/bvh_build.cpp src/bvh_pack.cpp src/bvh_refit.cpp src/bvh_traversal.cpp src/bvh_single.cpp src/spectral.cpp src/texture_io.cpp src/bvh8.cpp src/medium_grid.cpp src/sobol_packet.cpp)
target_include_directories(rt_replay PRIVATE include)
target_link_libraries(rt_replay PRIVATE Threads::Threads)
target_compile_definitions(rt_replay PRIVATE RT_REPLAY)
if(MSVC)
  target_compile_options(rt_replay PRIVATE /fp:precise)
endif()
if(BUILD_TESTING)
  add_test(NAME replay_paths COMMAND rt_replay
    ${CMAKE_CURRENT_SOURCE_DIR}/scenes/cornell.rt
    ${CMAKE_CURRENT_BINARY_DIR}/replay.pfm 1 61 3 --sah --bvh8 --compact8 --near-auto)
endif()
if(BUILD_TESTING)
  add_executable(rt_emitter_cv tests/emitter_cv.cpp)
  target_link_libraries(rt_emitter_cv PRIVATE rtcore)
  add_test(NAME emitter_cv COMMAND rt_emitter_cv)
endif()
# The regular renderer and replay tests never load Embree.
option(RT_ENABLE_EMBREE "Build separate Intel Embree 4 comparison binaries" OFF)
if(RT_ENABLE_EMBREE)
  find_package(embree 4 CONFIG REQUIRED)
  add_library(rt_embree_core src/rt.cpp src/cpu_primary.cpp src/bvh_build.cpp src/bvh_pack.cpp src/bvh_refit.cpp src/bvh_traversal.cpp src/bvh_single.cpp src/spectral.cpp src/texture_io.cpp src/bvh8.cpp src/medium_grid.cpp src/sobol_packet.cpp src/embree.cpp)
  target_compile_definitions(rt_embree_core PUBLIC RT_WITH_EMBREE=1)
  target_include_directories(rt_embree_core PUBLIC include)
  target_link_libraries(rt_embree_core PUBLIC embree)
  if(MSVC)
    target_compile_options(rt_embree_core PRIVATE /W4 /fp:precise)
  else()
    target_compile_options(rt_embree_core PRIVATE -Wall -Wextra -Wpedantic)
  endif()
  function(rt_embree_program target source)
    add_executable(${target} ${source})
    target_link_libraries(${target} PRIVATE rt_embree_core)
    if(WIN32)
      foreach(dll embree4.dll tbb12.dll tbbmalloc.dll)
        if(EXISTS "${EMBREE_ROOT_DIR}/bin/${dll}")
          add_custom_command(TARGET ${target} POST_BUILD
            COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${EMBREE_ROOT_DIR}/bin/${dll}" "$<TARGET_FILE_DIR:${target}>" VERBATIM)
        endif()
      endforeach()
    endif()
  endfunction()
  rt_embree_program(rt_embree src/main.cpp)
  target_link_libraries(rt_embree PRIVATE Threads::Threads)
  rt_embree_program(rt_ray_stream src/ray_stream.cpp)
  if(BUILD_TESTING)
    rt_embree_program(rt_embree_tests tests/embree.cpp)
    add_test(NAME embree_geometry COMMAND rt_embree_tests)
    add_test(NAME embree_frame COMMAND "${CMAKE_COMMAND}"
      "-Dscene=${CMAKE_CURRENT_SOURCE_DIR}/scenes/many_lights.rt"
      "-Dcpu=$<TARGET_FILE:rt_render>" "-Dembree=$<TARGET_FILE:rt_embree>"
      -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/embree_frame.cmake")
  endif()
endif()

option(RT_LIVE_NRD "Enable GPU-resident RELAX in interactive renderers" OFF)
if(RT_LIVE_NRD)
  foreach(live_target rt_dxr rt_nri_vk_gbuffer_probe)
    if(TARGET ${live_target})
      target_compile_definitions(${live_target} PRIVATE RT_LIVE_NRD)
      target_include_directories(${live_target} PRIVATE "${RT_NRD_ROOT}/Include" "${RT_NRD_ROOT}/Integration")
      target_link_libraries(${live_target} PRIVATE "${RT_NRD_LIBRARY}" "${RT_SHADERMAKE_LIBRARY}")
      if(live_target STREQUAL "rt_dxr")
        target_include_directories(rt_dxr PRIVATE "${RT_NRI_ROOT}/Include")
        target_link_libraries(rt_dxr PRIVATE "${RT_NRI_LIBRARY}")
        add_custom_command(TARGET rt_dxr POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy_if_different
          "${RT_NRI_RUNTIME}" "$<TARGET_FILE_DIR:rt_dxr>/NRI.dll")
      endif()
    endif()
  endforeach()
endif()

# Extract Microsoft.Direct3D.DirectStorage (NuGet) outside the source tree.
set(RT_DSTORAGE_ROOT "" CACHE PATH "Extracted DirectStorage package root for studio streaming")
if(WIN32 AND RT_DSTORAGE_ROOT)
  if(CMAKE_GENERATOR_PLATFORM MATCHES "[Aa][Rr][Mm]64" OR CMAKE_SYSTEM_PROCESSOR MATCHES "[Aa][Rr][Mm]64")
    set(rt_ds_arch ARM64)
  elseif(CMAKE_SIZEOF_VOID_P EQUAL 8)
    set(rt_ds_arch x64)
  else()
    set(rt_ds_arch x86)
  endif()
  foreach(rt_target rt_dxr rt_dxr_agility rt_nri_vk_gbuffer_probe)
    if(TARGET ${rt_target})
      target_include_directories(${rt_target} PRIVATE "${RT_DSTORAGE_ROOT}/native/include")
      foreach(rt_file dstorage.dll dstoragecore.dll)
        add_custom_command(TARGET ${rt_target} POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy_if_different
          "${RT_DSTORAGE_ROOT}/native/bin/${rt_ds_arch}/${rt_file}" "$<TARGET_FILE_DIR:${rt_target}>" VERBATIM)
      endforeach()
    endif()
  endforeach()
endif()

option(RT_STUDIO_SWAPCHAIN "Build Windows Ray Studio DXGI/Vulkan presenter" OFF)
if(WIN32 AND RT_STUDIO_SWAPCHAIN)
  find_package(Vulkan REQUIRED)
  find_program(RT_STUDIO_DXC dxc HINTS "$ENV{VULKAN_SDK}/Bin" REQUIRED)
  set(film_shader "${CMAKE_CURRENT_SOURCE_DIR}/apps/ray_studio/display.hlsl")
  foreach(format dxil spirv)
    set(flags)
    if(format STREQUAL "spirv")
      set(flags -spirv -fspv-target-env=vulkan1.1)
    endif()
    set(header "${CMAKE_CURRENT_BINARY_DIR}/display_${format}.h")
    add_custom_command(OUTPUT "${header}" DEPENDS "${film_shader}"
      COMMAND "${RT_STUDIO_DXC}" -T cs_6_0 -HV 2021 -Ges ${flags}
        -Vn display_${format} -Fh "${header}" "${film_shader}" VERBATIM)
  endforeach()
  add_library(rt_studio_swapchain SHARED apps/ray_studio/swapchain.cpp display_dxil.h display_spirv.h)
  target_include_directories(rt_studio_swapchain PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
  target_compile_features(rt_studio_swapchain PRIVATE cxx_std_17)
  target_link_libraries(rt_studio_swapchain PRIVATE Vulkan::Vulkan dxgi d3d12)
endif()
