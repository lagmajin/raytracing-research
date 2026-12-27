#!/usr/bin/env python3
"""Compare the shared preview CLI across CPU, Vulkan, and DXR adapters."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm  # noqa: E402


def run(command: list[str], expect_success: bool) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    if (result.returncode == 0) != expect_success:
        raise RuntimeError(f"unexpected exit {result.returncode}: {' '.join(command)}\n{result.stdout}\n{result.stderr}")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu-build-dir", type=Path, required=True)
    parser.add_argument("--vulkan-build-dir", type=Path, required=True)
    parser.add_argument("--dxr-build-dir", type=Path, required=True)
    parser.add_argument("--scene", type=Path, default=ROOT / "tests/data/hybrid_attribute_multilight.rt")
    args = parser.parse_args()
    build_dirs = {"cpu": args.cpu_build_dir.resolve(), "vulkan": args.vulkan_build_dir.resolve(),
                  "dxr": args.dxr_build_dir.resolve()}
    scene = args.scene.resolve()
    images = {}
    with tempfile.TemporaryDirectory(prefix="hybrid-preview-backends-") as temp:
        output = Path(temp)
        for backend, build_dir in build_dirs.items():
            png = output / f"{backend}.png"
            pfm = output / f"{backend}.pfm"
            result = run([sys.executable, str(ROOT / "tools/hybrid_preview.py"), str(scene),
                          "--backend", backend, "--build-dir", str(build_dir),
                          "--output", str(png), "--pfm-output", str(pfm)], expect_success=True)
            if not png.is_file() or not pfm.is_file() or "preview_png=" not in result.stdout:
                raise RuntimeError(f"{backend} did not create both preview outputs:\n{result.stdout}")
            with Image.open(png) as image:
                if image.size != (64, 64):
                    raise RuntimeError(f"{backend} PNG has unexpected dimensions {image.size}")
            linear = read_pfm(pfm)
            if linear.shape != (64, 64, 3) or not np.isfinite(linear).all():
                raise RuntimeError(f"{backend} PFM has invalid shape/data {linear.shape}")
            images[backend] = linear

        pairwise = {}
        for a, b in (("cpu", "vulkan"), ("cpu", "dxr"), ("vulkan", "dxr")):
            difference = float(np.max(np.abs(images[a] - images[b])))
            if difference > 5e-5:
                raise RuntimeError(f"{a}/{b} linear image difference {difference:.9g} exceeds 5e-5")
            pairwise[f"{a}_vs_{b}"] = difference

        unsupported_dir = output / "unsupported"
        unsupported_dir.mkdir()
        source = ROOT / "tests/data/hybrid_attribute_triangle.rt"
        for name in ("hybrid_attribute_triangle.rt", "hybrid_attribute_triangle.obj", "hybrid_attribute_albedo.pfm"):
            shutil.copy2(source.parent / name, unsupported_dir / name)
        unsupported = unsupported_dir / "unsupported-normal-map.rt"
        unsupported.write_text((unsupported_dir / "hybrid_attribute_triangle.rt").read_text(encoding="ascii")
                               + "normal-map hybrid_attribute_albedo.pfm\n", encoding="ascii")
        for backend, build_dir in build_dirs.items():
            png = output / f"unsupported-{backend}.png"
            result = run([sys.executable, str(ROOT / "tools/hybrid_preview.py"), str(unsupported),
                          "--backend", backend, "--build-dir", str(build_dir), "--output", str(png)],
                         expect_success=False)
            combined = result.stdout + result.stderr
            if "preview render failed" not in combined or "normal" not in combined.lower() or png.exists():
                raise RuntimeError(f"{backend} unsupported error was not propagated or PNG was created:\n{combined}")
        print("backends=cpu,vulkan,dxr image_size=64x64 output=PFM+PNG unsupported_normal_map=propagated "
              + "linear_max_abs=" + ",".join(f"{key}:{value:.9g}" for key, value in pairwise.items()))


if __name__ == "__main__":
    main()
