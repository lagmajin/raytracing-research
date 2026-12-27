#!/usr/bin/env python3
"""Render a hybrid preview with a selected backend and convert its linear PFM to PNG."""
from __future__ import annotations

import argparse
import importlib
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path, help="scene file accepted by the selected backend")
    parser.add_argument("--backend", default="vulkan", help="backend adapter to use (cpu, vulkan, or dxr)")
    parser.add_argument("--output", type=Path, default=Path("out/hybrid-preview.png"), help="display PNG output")
    parser.add_argument("--pfm-output", type=Path, help="optional persistent linear RGB PFM output")
    parser.add_argument("--build-dir", type=Path,
                        help="backend-specific CMake build directory (default: a separate directory per backend)")
    parser.add_argument("--exposure", type=float, default=1.0)
    parser.add_argument("--exposure-ev", type=float, default=0.0)
    parser.add_argument("--auto-exposure", action="store_true")
    parser.add_argument("--tone-map", choices=("linear", "reinhard", "reinhard-luminance"), default="reinhard")
    parser.add_argument("--light-mix-dir", type=Path, help="new directory for Vulkan Light Mix v2 layers")
    parser.add_argument("--indirect-bounces", type=int, choices=range(1, 5),
                        help="Vulkan path segments after the primary hit (auto for mirror, glass and environment)")
    parser.add_argument("--indirect-samples", type=int, help="paths per shaded pixel, 1..64 (default 8)")
    args = parser.parse_args()
    options = {}
    if args.indirect_samples is not None and (not args.indirect_bounces or not 1 <= args.indirect_samples <= 64):
        parser.error("--indirect-samples requires --indirect-bounces and a sample count of 1..64")
    if args.indirect_bounces:
        if args.backend != "vulkan":
            parser.error("--indirect-bounces requires Vulkan")
        options.update(indirect_bounces=args.indirect_bounces, indirect_samples=args.indirect_samples or 8)
    if args.light_mix_dir:
        if args.backend != "vulkan" or args.light_mix_dir.exists():
            parser.error("--light-mix-dir requires Vulkan and a new directory")
        options["light_mix_dir"] = args.light_mix_dir.resolve()
    if not math.isfinite(args.exposure) or args.exposure < 0 or not math.isfinite(args.exposure_ev):
        parser.error("exposure values must be finite and exposure must be non-negative")
    scene = args.scene.resolve()
    if not scene.is_file():
        parser.error(f"scene file does not exist: {scene}")
    output = args.output.resolve()
    pfm_output = args.pfm_output.resolve() if args.pfm_output else None
    if pfm_output == output:
        parser.error("--pfm-output and --output must be different paths")
    if args.light_mix_dir:
        layers = options["light_mix_dir"]
        if any(path and (path == layers or layers in path.parents) for path in (output, pfm_output)):
            parser.error("keep preview outputs outside the Light Mix directory")
    module_name = f"hybrid_preview_{args.backend}"
    try:
        backend = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name != module_name:
            raise
        parser.error(f"no preview adapter module found for backend {args.backend!r}")
    build_dir = args.build_dir.resolve() if args.build_dir else backend.default_build_dir(ROOT)

    output.parent.mkdir(parents=True, exist_ok=True)
    if pfm_output:
        pfm_output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hybrid-preview-") as temporary:
        linear_pfm = Path(temporary) / "render.pfm"
        try:
            render_log = backend.render(scene, linear_pfm, build_dir, ROOT, **options)
        except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
            print(f"hybrid-preview: {exc}", file=sys.stderr)
            return 1
        if not linear_pfm.is_file() or linear_pfm.stat().st_size == 0:
            print("hybrid-preview: backend returned without a non-empty PFM", file=sys.stderr)
            return 1
        preview_command = [sys.executable, str(ROOT / "tools/preview.py"), str(linear_pfm),
                           "--output", str(output), "--exposure", str(args.exposure),
                           "--exposure-ev", str(args.exposure_ev), "--tone-map", args.tone_map]
        if args.auto_exposure:
            preview_command.append("--auto-exposure")
        try:
            converted = subprocess.run(preview_command, cwd=ROOT, text=True, capture_output=True)
        except OSError as exc:
            print(f"hybrid-preview: cannot start preview converter: {exc}", file=sys.stderr)
            return 1
        if converted.returncode:
            print(converted.stdout, end="", file=sys.stdout)
            print(converted.stderr, end="", file=sys.stderr)
            return converted.returncode
        if pfm_output:
            shutil.copy2(linear_pfm, pfm_output)
    if render_log:
        print(render_log.rstrip())
    if args.light_mix_dir:
        print(f"light_mix_manifest={options['light_mix_dir'] / 'manifest.json'}")
    print(f"preview_png={output}")
    if pfm_output:
        print(f"linear_pfm={pfm_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
