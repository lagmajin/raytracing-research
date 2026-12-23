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

# Vary pixel denominators across consecutive rays in the same shadow packet.
# The 64x64 test input still averages 10 spp and has incomplete camera batches.
string(ASCII 1 7 13 19 pattern)
string(REPEAT "${pattern}" 1024 budget)
file(WRITE "worker-budget.bin" "${budget}")
unset(baseline)
render(budget-reference "${cpu}" --sah --sample-budget worker-budget.bin)
render(budget-row "${embree}" --embree-mode refine --embree-only --embree-pad 1e-6
  --embree-emitters plane --primary-packet 8 --shadow-packet 8 --shadow-row
  --workers 7 --resident 3 --sample-budget worker-budget.bin)
