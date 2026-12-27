#!/usr/bin/env python3
"""Exercise the one-command Vulkan preview and its clear unsupported-scene errors."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm  # noqa: E402


def run(command: list[str], success: bool) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    if (result.returncode == 0) != success:
        raise RuntimeError(f"unexpected exit {result.returncode}: {' '.join(command)}\n{result.stdout}\n{result.stderr}")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True,
                        help="existing opt-in Vulkan CMake directory to reuse")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="hybrid-preview-cli-") as temp:
        output = Path(temp)
        png = output / "preview.png"
        pfm = output / "preview.pfm"
        result = run([sys.executable, str(ROOT / "tools/hybrid_preview.py"),
                      str(ROOT / "tests/data/hybrid_attribute_multilight.rt"), "--backend", "vulkan",
                      "--build-dir", str(args.build_dir.resolve()), "--output", str(png), "--pfm-output", str(pfm)],
                     success=True)
        if "direct_shadow=ok" not in result.stdout or "preview_png=" not in result.stdout:
            raise RuntimeError(f"preview command did not report a rendered output:\n{result.stdout}")
        with Image.open(png) as image:
            if image.size != (64, 64):
                raise RuntimeError(f"unexpected preview size: {image.size}")
        linear = read_pfm(pfm)
        if linear.shape != (64, 64, 3) or not linear.any():
            raise RuntimeError(f"unexpected or empty linear PFM output: {linear.shape}")

        scene_dir = output / "unsupported-scene"
        scene_dir.mkdir()
        source = ROOT / "tests/data/hybrid_attribute_triangle.rt"
        for name in ("hybrid_attribute_triangle.rt", "hybrid_attribute_triangle.obj", "hybrid_attribute_albedo.pfm"):
            shutil.copy2(source.parent / name, scene_dir / name)
        unsupported = scene_dir / "normal-map.rt"
        unsupported.write_text((scene_dir / "hybrid_attribute_triangle.rt").read_text(encoding="ascii")
                               + "normal-map hybrid_attribute_albedo.pfm\n", encoding="ascii")
        rejected = run([sys.executable, str(ROOT / "tools/hybrid_preview.py"), str(unsupported),
                        "--backend", "vulkan", "--build-dir", str(args.build_dir.resolve()),
                        "--output", str(output / "must-not-exist.png")], success=False)
        if "does not support normal maps yet" not in rejected.stderr:
            raise RuntimeError(f"unsupported scene diagnostic was not preserved:\n{rejected.stdout}\n{rejected.stderr}")
        if (output / "must-not-exist.png").exists():
            raise RuntimeError("unsupported scene unexpectedly produced a preview PNG")
        print(f"preview_png=64x64 linear_pfm=64x64 backend=vulkan unsupported_normal_map=diagnosed")


if __name__ == "__main__":
    main()
