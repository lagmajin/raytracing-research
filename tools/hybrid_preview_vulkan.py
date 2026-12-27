"""Vulkan adapter for :mod:`hybrid_preview`.

Backend-specific build and render requirements stay in this adapter so the
shared preview orchestration can accept another renderer without changing its
PFM validation or display conversion path.
"""
from __future__ import annotations

import subprocess
from pathlib import Path


def _run(command: list[str], cwd: Path, label: str) -> str:
    try:
        result = subprocess.run(command, cwd=cwd, text=True, capture_output=True)
    except OSError as exc:
        raise RuntimeError(f"{label} could not start: {exc}") from exc
    output = result.stdout + result.stderr
    if result.returncode:
        raise RuntimeError(f"{label} failed (exit {result.returncode}):\n{output.strip()}")
    return output


def render(scene: Path, output_pfm: Path, build_dir: Path, root: Path) -> str:
    configure = ["cmake", "-S", str(root), "-B", str(build_dir),
                 "-DRT_ENABLE_NRI_PROBE=ON", "-DRT_NRI_ENABLE_D3D12=OFF"]
    configure_log = _run(configure, root, "Vulkan preview CMake configure")
    build_log = _run(["cmake", "--build", str(build_dir), "--config", "Release",
                      "--target", "rt_nri_vk_gbuffer_probe"],
                     root, "Vulkan preview build")
    executables = [build_dir / "rt_nri_vk_gbuffer_probe.exe", build_dir / "rt_nri_vk_gbuffer_probe",
                   build_dir / "Release/rt_nri_vk_gbuffer_probe.exe", build_dir / "Release/rt_nri_vk_gbuffer_probe"]
    executable = next((path for path in executables if path.is_file()), executables[0])
    vertex = build_dir / "nri-shaders" / "nri_gbuffer.vert.spv"
    fragment = build_dir / "nri-shaders" / "nri_gbuffer.frag.spv"
    compute = build_dir / "nri-shaders" / "nri_hybrid_direct_shadow.comp.spv"
    missing = [path for path in (executable, vertex, fragment, compute) if not path.is_file()]
    if missing:
        names = ", ".join(str(path) for path in missing)
        raise RuntimeError(f"Vulkan preview build did not produce required executable/shaders: {names}")
    render_log = _run([str(executable), str(scene), str(vertex), str(fragment),
                       "--position-mode", "ray-plane", "--direct-shadow", str(compute),
                       str(output_pfm), "--no-visibility", "--shadow-segment", "offset-origin"],
                      root, "Vulkan hybrid preview render")
    return render_log
