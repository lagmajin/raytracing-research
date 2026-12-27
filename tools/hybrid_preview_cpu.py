"""CPU adapter for the shared hybrid preview front end."""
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
    return root / "build-hybrid-preview-cpu"


def _ensure_configured(build_dir: Path, root: Path) -> str:
    required = {"RT_ENABLE_DXR": "OFF", "RT_ENABLE_NRI_PROBE": "OFF"}
    cache = build_dir / "CMakeCache.txt"
    if cache.is_file():
        text = cache.read_text(encoding="utf-8", errors="replace")
        if all(f"{key}:BOOL={value}" in text for key, value in required.items()):
            return ""
    command = ["cmake", "-S", str(root), "-B", str(build_dir), "-DCMAKE_BUILD_TYPE=Release",
               *[f"-D{key}={value}" for key, value in required.items()]]
    return _run(command, root, "CPU preview CMake configure")


def render(scene: Path, output_pfm: Path, build_dir: Path, root: Path) -> str:
    configure_log = _ensure_configured(build_dir, root)
    build_log = _run(["cmake", "--build", str(build_dir), "--config", "Release", "--target", "rt_hybrid_primary"],
                     root, "CPU preview build")
    candidates = [build_dir / "rt_hybrid_primary.exe", build_dir / "rt_hybrid_primary",
                  build_dir / "Release/rt_hybrid_primary.exe", build_dir / "Release/rt_hybrid_primary"]
    executable = next((path for path in candidates if path.is_file()), candidates[0])
    if not executable.is_file():
        raise RuntimeError(f"CPU preview build did not produce {executable}")
    visibility = output_pfm.with_suffix(".visibility.tsv")
    render_log = _run([str(executable), str(scene), "--dump-direct-attributes", str(output_pfm), str(visibility),
                       "--shadow-segment", "offset-origin"], root, "CPU hybrid preview render")
    visibility.unlink(missing_ok=True)
    return configure_log + build_log + render_log
