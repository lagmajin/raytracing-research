#!/usr/bin/env python3
"""Render one .rt scene with CPU, optional DXR, and Mitsuba for comparison."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile


SUPPORTED_MATERIALS = {"diffuse", "ggx", "ggx1", "mirror", "glass", "light"}


def _reference_module():
    try:
        import reference
    except ImportError as exc:
        raise RuntimeError("Mitsuba comparison needs numpy and tools/reference.py dependencies") from exc
    return reference


def _resized_scene(source, width, height):
    lines = source.read_text(encoding="utf-8-sig").splitlines()
    found = False
    output = []
    for line in lines:
        before, marker, comment = line.partition("#")
        words = before.split()
        if words and words[0] == "size":
            if found or len(words) != 3:
                raise ValueError("scene needs exactly one valid size command")
            output.append(f"size {width} {height}" + (f" #{comment}" if marker else ""))
            found = True
        else:
            output.append(line)
    if not found:
        raise ValueError("scene is missing its size command")
    return "\n".join(output) + "\n"


def _check_reference_compatibility(scene):
    unsupported = []
    for name, (kind, _color, _ior) in scene["materials"].items():
        mapped = kind.split(":", 1)[0] if kind.startswith("ggx") else kind
        if mapped not in SUPPORTED_MATERIALS:
            unsupported.append(f"{name} ({kind})")
    if unsupported:
        raise ValueError("Mitsuba reference does not support material(s): " + ", ".join(unsupported))


def _finite_image(image, label):
    import numpy as np
    a = np.asarray(image, dtype=np.float64)
    if a.ndim != 3 or a.shape[2] != 3:
        raise ValueError(f"{label} is not an HxWx3 RGB image")
    if not np.isfinite(a).all():
        raise ValueError(f"{label} contains NaN or infinity")
    return a


def _pair_metrics(a, b, reference, left_name, right_name):
    import numpy as np
    a, b = _finite_image(a, left_name), _finite_image(b, right_name)
    base = reference.metrics(a, b)
    delta = a - b
    norm = float(np.linalg.norm(delta.ravel()))
    ref_norm = float(np.linalg.norm(b.ravel()))
    return {
        "left": left_name,
        "right": right_name,
        "finite": True,
        "relative_l2": norm / ref_norm if ref_norm else None,
        "mean_difference_rgb": np.mean(delta, axis=(0, 1)).tolist(),
        "max_abs_difference": float(np.max(np.abs(delta))),
        **base,
    }


def _run_renderer(executable, scene_path, output, spp, seed, depth):
    result = subprocess.run([str(executable), str(scene_path), str(output), str(spp),
                             str(seed), str(depth)], capture_output=True, text=True)
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise RuntimeError(f"renderer failed ({executable}): {detail}")


def run(args):
    import numpy as np
    reference = _reference_module()
    source = Path(args.scene).resolve()
    cpu = Path(args.cpu).resolve()
    dxr = Path(args.dxr).resolve() if args.dxr else None
    prefix = Path(args.output).resolve()
    for executable, label in ((cpu, "CPU"), (dxr, "DXR")):
        if executable is not None and not executable.is_file():
            raise ValueError(f"{label} executable does not exist: {executable}")
    if not source.is_file():
        raise ValueError(f"scene does not exist: {source}")
    if args.spp < 1 or args.reference_spp < 1 or args.depth < 1 or args.seed < 0:
        raise ValueError("spp, reference-spp and depth must be positive; seed must be non-negative")
    if args.width < 1 or args.width > 16384:
        raise ValueError("width must be in [1,16384]")

    original = reference.read_scene(source)
    if "size" not in original:
        raise ValueError("scene is missing size")
    old_width, old_height = original["size"]
    if old_width < 1 or old_height < 1:
        raise ValueError("scene size must be positive")
    width = args.width
    height = max(1, int(math.floor(width * old_height / old_width + .5)))
    _check_reference_compatibility(original)

    try:
        import mitsuba as mi
    except ImportError as exc:
        raise RuntimeError("Mitsuba 3 is unavailable; run with the configured Mitsuba Python environment") from exc
    try:
        mi.set_variant("scalar_rgb")
    except Exception as exc:
        raise RuntimeError(f"cannot initialize Mitsuba scalar_rgb: {exc}") from exc

    prefix.parent.mkdir(parents=True, exist_ok=True)
    outputs = {"cpu": Path(str(prefix) + ".cpu.pfm"),
               "mitsuba": Path(str(prefix) + ".mitsuba.pfm"),
               "json": Path(str(prefix) + ".json")}
    if dxr:
        outputs["dxr"] = Path(str(prefix) + ".dxr.pfm")
    scene_text = _resized_scene(source, width, height)
    temp_scene = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", delete=False,
                                         dir=source.parent, prefix=".scene_parity_", suffix=".rt") as f:
            f.write(scene_text)
            temp_scene = Path(f.name)
        _run_renderer(cpu, temp_scene, outputs["cpu"], args.spp, args.seed, args.depth)
        if dxr:
            _run_renderer(dxr, temp_scene, outputs["dxr"], args.spp, args.seed, args.depth)
        mi_scene = reference.mitsuba_scene(reference.read_scene(temp_scene), mi, args.depth)
        start = __import__("time").perf_counter()
        ref_image = _finite_image(np.asarray(mi.render(mi_scene, spp=args.reference_spp, seed=args.seed)),
                                  "Mitsuba image")
        mitsuba_seconds = __import__("time").perf_counter() - start
        reference.write_pfm(outputs["mitsuba"], ref_image)
    except Exception as exc:
        if isinstance(exc, (RuntimeError, ValueError)):
            raise
        raise RuntimeError(f"Mitsuba reference render failed: {exc}") from exc
    finally:
        if temp_scene is not None:
            temp_scene.unlink(missing_ok=True)

    images = {name: _finite_image(reference.read_pfm(path), name)
              for name, path in outputs.items() if name != "json"}
    expected = (height, width, 3)
    for name, image in images.items():
        if image.shape != expected:
            raise ValueError(f"{name} PFM has shape {image.shape}, expected {expected}")
    comparisons = {
        "cpu_vs_mitsuba": _pair_metrics(images["cpu"], images["mitsuba"], reference, "cpu", "mitsuba")
    }
    if dxr:
        comparisons["dxr_vs_mitsuba"] = _pair_metrics(images["dxr"], images["mitsuba"],
                                                       reference, "dxr", "mitsuba")
        comparisons["cpu_vs_dxr"] = _pair_metrics(images["cpu"], images["dxr"], reference, "cpu", "dxr")
    report = {
        "scene": str(source),
        "size": {"width": width, "height": height, "source_width": old_width,
                 "source_height": old_height, "aspect_preserved": True},
        "settings": {"spp": args.spp, "reference_spp": args.reference_spp,
                     "seed": args.seed, "depth": args.depth},
        "images": {name: str(path) for name, path in outputs.items() if name != "json"},
        "render_seconds": {"mitsuba": mitsuba_seconds},
        "finite_images": {name: True for name in images},
        "comparisons": comparisons,
        "interpretation": "Monte Carlo renders are stochastic; differences are metrics, not an exact-equality test.",
    }
    outputs["json"].write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", help="input .rt scene (never modified)")
    parser.add_argument("--cpu", required=True, help="CPU renderer executable")
    parser.add_argument("--dxr", help="optional DXR renderer executable")
    parser.add_argument("--output", required=True, help="output prefix for PFM files and JSON")
    parser.add_argument("--width", type=int, default=128, help="small comparison width; aspect is preserved")
    parser.add_argument("--spp", type=int, default=8, help="CPU/DXR samples per pixel")
    parser.add_argument("--reference-spp", type=int, default=32, help="Mitsuba samples per pixel")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--depth", type=int, default=6)
    args = parser.parse_args(argv)
    try:
        report = run(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"check_scene_parity: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
