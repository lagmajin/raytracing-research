option(RT_ENABLE_SLANG "Build optional Slang shader targets" OFF)
if(RT_ENABLE_SLANG)
  find_program(RT_SLANGC NAMES slangc HINTS "$ENV{VULKAN_SDK}/Bin" REQUIRED)
  set(_root "${CMAKE_CURRENT_SOURCE_DIR}")
  set(_dir "${CMAKE_CURRENT_BINARY_DIR}/slang")
  file(MAKE_DIRECTORY "${_dir}")
  function(rt_slang source output target profile)
    add_custom_command(OUTPUT "${_dir}/${output}"
      COMMAND "${RT_SLANGC}" "${_root}/shaders/${source}" -entry main -stage compute
        -target ${target} -profile ${profile} -O3 ${ARGN}
        -depfile "${_dir}/${output}.d" -o "${_dir}/${output}"
      DEPENDS "${_root}/shaders/${source}"
      DEPFILE "${_dir}/${output}.d" VERBATIM)
  endfunction()
  rt_slang(material_probe.slang material.spv spirv spirv_1_5)
  add_custom_target(rt_slang_material DEPENDS "${_dir}/material.spv")
  if(WIN32)
    rt_slang(pathtrace.hlsl kitchen.dxil dxil sm_6_5 -DRT_CHECKER=1 -DRT_LOCAL_CLOTH=1
      -DRT_TRANSPORT_POLICY=1 -DRT_TRIANGLE_QUERY=1 -DRT_MIS_BALANCE_256=256
      -DRT_MARS109=2 -DRT_OPAQUE_ONCE99=1 -DRT_NO_WITNESS99=1 -DRT_PROBE=0)
    add_custom_target(rt_slang_dxr DEPENDS "${_dir}/kitchen.dxil")
  endif()
endif()
option(RT_ENABLE_MATERIALX "Enable offline MaterialX SDK importer checks" OFF)
if(RT_ENABLE_MATERIALX)
  find_package(Python3 COMPONENTS Interpreter REQUIRED)
  add_custom_target(rt_materialx_check
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tools/test_openpbr_scene.py"
    VERBATIM)
endif()
if(RT_ENABLE_SLANG)
  find_package(Python3 COMPONENTS Interpreter REQUIRED)
  add_custom_target(rt_slang_vulkan
    COMMAND "${Python3_EXECUTABLE}" tools/slang_kitchen.py "${_dir}/kitchen.spv" --slangc "${RT_SLANGC}"
    WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}" VERBATIM)
endif()
