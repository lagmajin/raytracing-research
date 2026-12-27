"""DXR adapter for the shared hybrid preview front end."""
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
    return root / "build-hybrid-preview-dxr"


def _ensure_configured(build_dir: Path, root: Path) -> str:
    required = {"RT_ENABLE_DXR": "ON", "RT_ENABLE_NRI_PROBE": "OFF"}
    cache = build_dir / "CMakeCache.txt"
    if cache.is_file():
        text = cache.read_text(encoding="utf-8", errors="replace")
        if all(f"{key}:BOOL={value}" in text for key, value in required.items()):
            return ""
    command = ["cmake", "-S", str(root), "-B", str(build_dir), "-DCMAKE_BUILD_TYPE=Release",
               *[f"-D{key}={value}" for key, value in required.items()]]
    return _run(command, root, "DXR preview CMake configure")


def render(scene: Path, output_pfm: Path, build_dir: Path, root: Path) -> str:
    configure_log = _ensure_configured(build_dir, root)
    build_log = _run(["cmake", "--build", str(build_dir), "--config", "Release",
                      "--target", "rt_dxr_hybrid_primary"], root, "DXR preview build")
    candidates = [build_dir / "rt_dxr_hybrid_primary.exe", build_dir / "rt_dxr_hybrid_primary",
                  build_dir / "Release/rt_dxr_hybrid_primary.exe", build_dir / "Release/rt_dxr_hybrid_primary"]
    executable = next((path for path in candidates if path.is_file()), candidates[0])
    vertex = build_dir / "dxr_hybrid_primary.vs.dxil"
    fragment = build_dir / "dxr_hybrid_primary.ps.dxil"
    compute = build_dir / "dxr_hybrid_shadow.cs.dxil"
    missing = [path for path in (executable, vertex, fragment, compute) if not path.is_file()]
    if missing:
        names = ", ".join(str(path) for path in missing)
        raise RuntimeError(f"DXR preview build did not produce required executable/shaders: {names}")
    output_prefix = output_pfm.with_suffix("")
    render_log = _run([str(executable), str(scene), str(vertex), str(fragment), str(compute),
                       "--shadow-segment", "offset-origin", "--no-visibility", "--output-prefix", str(output_prefix)],
                      root, "DXR hybrid preview render")
    produced = output_prefix.with_suffix(".pfm")
    if produced != output_pfm:
        produced.replace(output_pfm)
    return configure_log + build_log + render_log
