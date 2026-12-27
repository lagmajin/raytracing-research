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
    parser.add_argument("--tone-map", choices=("linear", "reinhard", "reinhard-luminance", "aces"), default="reinhard")
    parser.add_argument("--light-mix-dir", type=Path, help="new directory for Vulkan Light Mix v2 layers")
    parser.add_argument("--indirect-bounces", type=int, choices=range(1, 5),
                        help="Vulkan path segments after the primary hit (auto for mirror, glass and environment)")
    parser.add_argument("--indirect-samples", type=int, help="paths per shaded pixel, 1..64 (default 8)")
    parser.add_argument("--area-samples", type=int, help="Vulkan samples per area light on primary diffuse hits (1..64)")
    parser.add_argument("--mis", action="store_true", help="combine area and BSDF samples with power weights")
    parser.add_argument("--env-importance", action="store_true", help="mix HDRI luminance sampling with BSDF directions")
    parser.add_argument("--area-floor", type=int, help="minimum production points per lamp after the adaptive pilot")
    parser.add_argument("--adaptive-area", action="store_true", help="allocate 16..64 area samples using a separate pilot")
    parser.add_argument("--glass-events", type=Path, help="write glass reflection, transmission and total internal reflection path fractions")
    parser.add_argument("--ssaa", type=int, choices=range(1, 5), default=1, help="Vulkan subpixel grid side length")
    parser.add_argument("--mipmaps", action="store_true", help="filter minified Vulkan albedo textures with trilinear mipmaps")
    parser.add_argument("--instance-triangles", type=int, help="share Vulkan BLAS for exact translated groups of N triangles")
    parser.add_argument("--denoise", action="store_true", help="filter the Vulkan display using depth, normals and materials")
    parser.add_argument("--denoised-pfm", type=Path, help="save a separate filtered linear image")
    parser.add_argument("--denoise-passes", type=int, choices=(1, 2, 3, 4), default=2)
    args = parser.parse_args()
    options = {}
    if args.instance_triangles is not None:
        if args.backend != "vulkan" or not 1 <= args.instance_triangles <= 0xffffffff:
            parser.error("--instance-triangles requires Vulkan and a positive group size")
        options["instance_triangles"] = args.instance_triangles
    if args.mipmaps:
        if args.backend != "vulkan":
            parser.error("--mipmaps requires Vulkan")
        options["mipmaps"] = True
    if args.ssaa != 1:
        if args.backend != "vulkan":
            parser.error("--ssaa requires Vulkan")
        options["ssaa"] = args.ssaa
    if args.area_floor is not None:
        if not args.adaptive_area or not 4 <= args.area_floor < (args.area_samples or 32) - 4:
            parser.error("--area-floor requires --adaptive-area and 4 <= floor < area-samples minus 4")
        options["area_floor"] = args.area_floor
    if args.adaptive_area:
        if args.backend != "vulkan" or (args.area_samples is not None and args.area_samples < 16):
            parser.error("--adaptive-area requires Vulkan and 16..64 area samples")
        options["adaptive_area"] = True
    if args.glass_events:
        if args.backend != "vulkan" or args.glass_events.exists():
            parser.error("--glass-events requires Vulkan and a new output file")
        options["glass_events"] = args.glass_events.resolve()
    if args.env_importance:
        if args.backend != "vulkan":
            parser.error("--env-importance requires Vulkan")
        options["env_importance"] = True
    if args.mis:
        if args.backend != "vulkan" or args.area_samples == 1:
            parser.error("--mis requires Vulkan and at least two area samples")
        options["mis"] = True
    if args.area_samples is not None:
        if args.backend != "vulkan" or not 1 <= args.area_samples <= 64:
            parser.error("--area-samples requires Vulkan and a count of 1..64")
        options["area_samples"] = args.area_samples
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
    if args.glass_events:
        events = options["glass_events"]
        if events in (output, pfm_output) or (args.light_mix_dir and options["light_mix_dir"] in (events, *events.parents)):
            parser.error("keep glass events separate from preview and Light Mix outputs")
        events.parent.mkdir(parents=True, exist_ok=True)
    if pfm_output == output:
        parser.error("--pfm-output and --output must be different paths")
    if args.light_mix_dir:
        layers = options["light_mix_dir"]
        if any(path and (path == layers or layers in path.parents) for path in (output, pfm_output)):
            parser.error("keep preview outputs outside the Light Mix directory")
    if (args.denoise or args.denoised_pfm) and args.backend != "vulkan":
        parser.error("guided denoising requires Vulkan")
    if args.denoised_pfm:
        filtered = args.denoised_pfm.resolve()
        if filtered.exists() or filtered in (output, pfm_output, options.get("glass_events")) or (
                args.light_mix_dir and options["light_mix_dir"] in (filtered, *filtered.parents)):
            parser.error("--denoised-pfm needs a separate new file outside Light Mix")
        filtered.parent.mkdir(parents=True, exist_ok=True)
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
        display_pfm = linear_pfm
        if args.denoise or args.denoised_pfm:
            options["guides"] = Path(temporary) / "guides.raw"
        try:
            render_log = backend.render(scene, linear_pfm, build_dir, ROOT, **options)
        except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
            print(f"hybrid-preview: {exc}", file=sys.stderr)
            return 1
        if not linear_pfm.is_file() or linear_pfm.stat().st_size == 0:
            print("hybrid-preview: backend returned without a non-empty PFM", file=sys.stderr)
            return 1
        if "guides" in options:
            from hybrid_denoise import denoise
            display_pfm = Path(temporary) / "filtered.pfm"
            try:
                denoise(linear_pfm, options["guides"], args.ssaa, args.denoise_passes, display_pfm)
            except (OSError, ValueError) as exc:
                print(f"hybrid-preview: {exc}", file=sys.stderr)
                return 1
        preview_command = [sys.executable, str(ROOT / "tools/preview.py"), str(display_pfm),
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
        if args.denoised_pfm:
            shutil.copy2(display_pfm, filtered)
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
