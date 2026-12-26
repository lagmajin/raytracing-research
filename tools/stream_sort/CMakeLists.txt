cmake_minimum_required(VERSION 3.21)
project(stream_sort LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
find_package(Threads REQUIRED)
set(BUILD_TESTING OFF CACHE BOOL "" FORCE)
set(RT_ENABLE_EMBREE ON CACHE BOOL "" FORCE)
add_subdirectory(../.. repository EXCLUDE_FROM_ALL)
add_executable(rt_stream_sort probe.cpp)
target_link_libraries(rt_stream_sort PRIVATE rt_embree_core Threads::Threads)

# A private instrumented copy exposes the selected light only during capture.
find_package(embree 4 CONFIG REQUIRED)
set(root "${CMAKE_CURRENT_SOURCE_DIR}/../..")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${root}/src/rt.cpp")
file(READ "${root}/src/rt.cpp" instrumented)
set(marker "if(stats.stream) stats.stream->shadow.push_back(shadow);")
string(REPLACE "${marker}"
  "if(stats.stream) { stats.stream->shadow.push_back(shadow); recordShadowLight(id); }"
  patched "${instrumented}")
if(patched STREQUAL instrumented)
  message(FATAL_ERROR "Shadow capture hook was not found")
endif()
file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/rt_shadow_id.cpp"
  "namespace rt { void recordShadowLight(int); }\n${patched}")
add_library(rt_shadow_id_core STATIC
  "${CMAKE_CURRENT_BINARY_DIR}/rt_shadow_id.cpp"
  "${root}/src/bvh8.cpp" "${root}/src/bvh_single.cpp" "${root}/src/bvh_build.cpp" "${root}/src/bvh_pack.cpp" "${root}/src/bvh_traversal.cpp"
  "${root}/src/texture_io.cpp" "${root}/src/spectral.cpp" "${root}/src/medium_grid.cpp"
  "${root}/src/sobol_packet.cpp" "${root}/src/embree.cpp")
target_include_directories(rt_shadow_id_core PUBLIC "${root}/include" PRIVATE "${root}/src")
target_compile_definitions(rt_shadow_id_core PUBLIC RT_WITH_EMBREE=1)
target_link_libraries(rt_shadow_id_core PUBLIC embree Threads::Threads)
if(MSVC)
  set_source_files_properties("${root}/src/bvh8.cpp" "${root}/src/bvh_single.cpp" "${root}/src/sobol_packet.cpp"
    PROPERTIES COMPILE_OPTIONS "/arch:AVX2")
  target_compile_options(rt_shadow_id_core PRIVATE /fp:precise)
else()
  set_source_files_properties("${root}/src/bvh8.cpp" "${root}/src/bvh_single.cpp" "${root}/src/sobol_packet.cpp"
    PROPERTIES COMPILE_OPTIONS "-mavx2")
endif()
add_executable(rt_shadow_id shadow_id.cpp)
target_link_libraries(rt_shadow_id PRIVATE rt_shadow_id_core)
