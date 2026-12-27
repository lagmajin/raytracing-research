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


def default_build_dir(root: Path) -> Path:
    return root / "build-hybrid-preview-vulkan"


def _ensure_configured(build_dir: Path, root: Path) -> str:
    required = {
        "RT_ENABLE_DXR": "OFF",
        "RT_ENABLE_NRI_PROBE": "ON",
        "RT_NRI_ENABLE_D3D12": "OFF",
    }
    cache = build_dir / "CMakeCache.txt"
    if cache.is_file():
        text = cache.read_text(encoding="utf-8", errors="replace")
        if all(f"{key}:BOOL={value}" in text for key, value in required.items()):
            return ""
    command = ["cmake", "-S", str(root), "-B", str(build_dir), "-DCMAKE_BUILD_TYPE=Release",
               *[f"-D{key}={value}" for key, value in required.items()]]
    return _run(command, root, "Vulkan preview CMake configure")


def render(scene: Path, output_pfm: Path, build_dir: Path, root: Path, *,
           light_mix_dir: Path | None = None, indirect_bounces: int = 0, indirect_samples: int = 8,
           area_samples: int = 1, mis: bool = False, env_importance: bool = False,
           adaptive_area: bool = False, area_floor: int | None = None,
           glass_events: Path | None = None, ssaa: int = 1, mipmaps: bool = False,
           instance_triangles: int | None = None, guides: Path | None = None) -> str:
    configure_log = _ensure_configured(build_dir, root)
    build_log = _run(["cmake", "--build", str(build_dir), "--config", "Release",
                      "--target", "rt_nri_vk_gbuffer_probe"],
                     root, "Vulkan preview build")
    executables = [build_dir / "rt_nri_vk_gbuffer_probe.exe", build_dir / "rt_nri_vk_gbuffer_probe",
                   build_dir / "Release/rt_nri_vk_gbuffer_probe.exe", build_dir / "Release/rt_nri_vk_gbuffer_probe"]
    executable = next((path for path in executables if path.is_file()), executables[0])
    vertex = build_dir / "nri-shaders" / "nri_gbuffer.vert.spv"
    fragment = build_dir / "nri-shaders" / "nri_gbuffer.frag.spv"
    compute = build_dir / "nri-shaders" / "nri_hybrid_direct_shadow.compact.spv"
    missing = [path for path in (executable, vertex, fragment, compute) if not path.is_file()]
    if missing:
        names = ", ".join(str(path) for path in missing)
        raise RuntimeError(f"Vulkan preview build did not produce required executable/shaders: {names}")
    extra = ["--light-mix-dir", str(light_mix_dir)] if light_mix_dir else []
    if guides:
        extra.extend(["--denoise-guides", str(guides)])
    if instance_triangles:
        extra.extend(["--instance-triangles", str(instance_triangles)])
    if mipmaps:
        extra.append("--mipmaps")
    if ssaa != 1:
        extra.extend(["--ssaa", str(ssaa)])
    if adaptive_area:
        extra.append("--adaptive-area")
    if area_floor is not None:
        extra.extend(["--area-floor", str(area_floor)])
    if glass_events:
        extra.extend(["--glass-events", str(glass_events)])
    if env_importance:
        extra.append("--env-importance")
    if mis:
        extra.append("--mis")
    if area_samples != 1:
        extra.extend(["--area-samples", str(area_samples)])
    if indirect_bounces:
        extra.extend(["--indirect-bounces", str(indirect_bounces), "--indirect-samples", str(indirect_samples)])
    render_log = _run([str(executable), str(scene), str(vertex), str(fragment),
                       "--triangle-positions", "vertex-buffer", "--position-mode", "ray-plane", "--direct-shadow", str(compute),
                       str(output_pfm), "--no-visibility", "--shadow-segment", "offset-origin", *extra],
                      root, "Vulkan hybrid preview render")
    return render_log
