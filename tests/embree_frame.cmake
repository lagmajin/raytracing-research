# Exercise incomplete packets, off mode, and the no-custom-BVH path.
function(render name exe)
  execute_process(COMMAND "${exe}" "${scene}" "${name}.pfm" 10 12101 6
    --camera-sobol --path-sobol --guard-cv --light-sampling grid ${ARGN}
    RESULT_VARIABLE status OUTPUT_QUIET)
  if(NOT status EQUAL 0)
    message(FATAL_ERROR "Failed rendering ${name}")
  endif()
  file(SHA256 "${name}.pfm" digest)
  if(DEFINED baseline AND NOT digest STREQUAL baseline)
    message(FATAL_ERROR "PFM differs for ${name}")
  endif()
  set(baseline "${digest}" PARENT_SCOPE)
endfunction()
render(sah-default "${cpu}" --sah)
foreach(bins 4 8 16 32)
  render(sah-${bins} "${cpu}" --sah-bins ${bins})
endforeach()
render(parallel "${cpu}" --sah --workers 3 --resident 4)
render(embree-off "${embree}" --embree-mode off --sah)
foreach(width 4 8)
  render(packet-${width} "${embree}" --embree-mode refine --embree-only
    --embree-emitters plane --primary-packet ${width} --shadow-packet ${width})
  render(row-${width} "${embree}" --embree-mode refine --embree-only
    --embree-emitters plane --primary-packet ${width} --shadow-packet ${width} --shadow-row --workers 5 --resident 3)
endforeach()
foreach(invalid "--shadow-row" "--sah-bins;7" "--primary-packet;3" "--embree-only;--embree-mode;off")
  execute_process(COMMAND "${embree}" "${scene}" rejected.pfm 10 12101 6
    --camera-sobol --path-sobol ${invalid} RESULT_VARIABLE status OUTPUT_QUIET ERROR_QUIET)
  if(status EQUAL 0)
    message(FATAL_ERROR "Accepted invalid options ${invalid}")
  endif()
endforeach()
