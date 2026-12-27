# Carbon build and interop experiment

## Scope

This is an isolated evaluation of Carbon as a possible incremental C++ replacement, with particular attention to compile time and files left after a build. It does not change the renderer's default CMake graph. `experiments/carbon/sample_budget_validation.carbon` ports the nonzero-byte and exact-mean loop from `include/sample_budget.hpp` for four fixed test values and calls C++ `putchar` through `import Cpp`. The fixed-size input and Carbon-owned `Run` entry point make it a compiler/interoperability smoke test, not a replacement for the renderer's file reader.

## Toolchain and reproduction

The run used Carbon's official `0.0.0-0.nightly.2026.12.26` Linux toolchain in Ubuntu 24.04 under WSL. The downloaded archive was 58,860,440 bytes; its extracted tree occupied about 195 MiB. Carbon is not on the Windows `PATH`, and the emitted program is a Linux ELF executable. This experiment therefore does not link Carbon into the Windows/MSVC renderer.

From the repository root inside WSL, with that toolchain extracted as `$CARBON_ROOT`:

```bash
"$CARBON_ROOT/bin/carbon" build --optimize=speed \
  --output=/tmp/sample-budget-validation \
  experiments/carbon/sample_budget_validation.carbon
/tmp/sample-budget-validation
```

Observed output was `PPP`: the valid byte sum passed, while a zero byte and a mismatched mean were rejected. The same Carbon compiler successfully compiled the C++ interop call to `<cstdio>`.

## Environment CDF slice

`experiments/carbon/environment_cdf_fixed.carbon` now ports the CDF construction for a fixed 2x2 lat-long grid. It uses the same row solid-angle formula and luminance weights as `EnvironmentDistribution`, and checks every CDF entry for an all-black environment and for one bright red cell. The expected CDFs are `[0.25, 0.5, 0.75, 1]` and `[0, 0, 1, 1]`; the Carbon program prints `PP`. The C++ standalone test now asserts the same CDF entries, and the targeted `environment_distribution` CTest passed.

```bash
"$CARBON_ROOT/bin/carbon" build --optimize=speed \
  --output=/tmp/environment-cdf-fixed \
  experiments/carbon/environment_cdf_fixed.carbon
/tmp/environment-cdf-fixed
```

This establishes numerical agreement for these two small inputs, not a mixed C++/Carbon call path. The Carbon prototype computes the per-cell mass while building the CDF but does not export a mass buffer. The production header remains unchanged; only its C++ test gained these analytic CDF assertions.

The C++-caller gate was also checked with a minimal `extern "C" fn Add(...)` Carbon declaration. The nightly rejected it with `unrecognized declaration introducer`. This only rules out that direct export spelling in this build; it does not negate the working Carbon-to-C++ import path. No supported C++ call path from the renderer has been established.

## Small compile-time comparison

For a limited compiler-startup comparison, the equivalent fixed four-byte validation loop in `sample_budget_validation_core.carbon` and `sample_budget_validation_core.cpp` was compiled five times each in alternating order. Both commands ran through the same bundled Carbon toolchain on WSL, wrote objects under `/mnt/c` (the Windows workspace filesystem), and measured wall time around each compiler process with Python `perf_counter`:

```bash
carbon compile --optimize=speed --output=carbon.o sample_budget_validation_core.carbon
carbon clang -- -std=c++20 -O2 -c sample_budget_validation_core.cpp -o cpp.o
```

| Compiler input | Median wall time | Trials |
| --- | ---: | ---: |
| C++ with bundled Clang | 289.298 ms | 5 |
| Carbon | 337.763 ms | 5 |

For this tiny function, Carbon took 48.465 ms more per invocation (16.8% slower, or 1.17× the C++ median). These values include process startup and WSL-to-Windows filesystem output. They are not a renderer build benchmark and do not predict larger translation units or incremental project builds.

## Intermediate files

Carbon's `build` command uses a temporary directory by default. After this small build completed, the output directory contained one executable (19,864 bytes). With `--no-use-temp-dir`, the current directory retained 33 object files plus the executable: 34 files totaling 67,032 bytes. This measures retained artifacts after completion only; peak temporary storage and temporary bytes written were not measured. The no-temp-dir option moves/retains intermediate objects and did not reduce the final file count or bytes in this experiment.

## Renderer migration candidates

The most useful first candidate for a larger build experiment is `include/environment_distribution.hpp`, not the largest `.cpp` file. It is a 4,396-byte, 93-line inline class included by `include/rt.hpp`; 46 files under `src/` and `tools/` include `rt.hpp`. Its CDF/mass construction is deterministic scalar math and is a better isolated boundary than the whole renderer core. The current class API still uses `std::vector`, exceptions, and scene-facing C++ types, so a Carbon implementation would first need a narrow, variable-length buffer interface and a supported C++ caller path.

`src/bvh_traversal.cpp` is larger (17,261 bytes, 390 lines) and has more potential algorithmic value, but it is already an implementation file compiled once and is coupled to the renderer's `Vec`, `Box`, primitive, and BVH types. `src/bvh_build.cpp` is 10,353 bytes and 264 lines with similar type coupling. Moving either would make a valuable algorithm-port study, but it is less likely to reduce repeated header compilation. `include/sample_budget.hpp` is only 842 bytes and 22 lines, so it remains a useful smoke test rather than a build-speed target.

Suggested order: extend the fixed 2x2 CDF prototype to variable-length flat buffers, prove C++ can call it on the supported renderer toolchain, then compare against an out-of-line C++ baseline. Keep `pdf` and direction sampling in C++ until the same function boundary and numerical parity are established. The current Carbon nightly has not yet been verified at that C++-caller gate.

## Decision and next step

The smoke test proves that this nightly can compile a small Carbon function and call a C++ standard-library function on WSL. It does not show a build-speed or temporary-storage win, and it does not let the Windows renderer call the Carbon validation function. Keep the existing C++ implementation intact. The next useful gate is a supported mixed-language build boundary for a variable-length budget buffer, followed by the same CPU/DXR behavior checks and a multi-translation-unit build measurement. Only migrate a production helper if that boundary builds on the renderer's supported toolchains and the measured whole-target result improves.

The official Carbon project still describes Carbon as experimental and its 0.1 milestone lists functioning C++ interop, CMake integration, and working toolchains on Windows/macOS/Linux as evaluation goals.

## References

- [Carbon project FAQ](https://carbonlang.dev/docs/project/faq/)
- [Carbon contribution tools](https://docs.carbon-lang.dev/docs/project/contribution_tools.html)
- [Carbon toolchain nightly releases](https://github.com/carbon-language/carbon-lang/releases)
- [Carbon project milestones](https://github.com/carbon-language/carbon-lang/blob/trunk/docs/project/milestones.md)
- [Carbon C++ interop design](https://github.com/carbon-language/carbon-lang/blob/trunk/docs/design/interoperability/README.md)
