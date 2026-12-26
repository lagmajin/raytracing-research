#!/usr/bin/env python3
"""Retest a metal-light angle on a held-out scene and compare equal-time spp controls."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import reference  # noqa: E402
from preview import display  # noqa: E402
from run_metal_angle_contrast import edit_scene, srgb_decode  # noqa: E402

LUMA = np.array([0.2126, 0.7152, 0.0722])
SCENES = {"tuning": ROOT / "scenes" / "studio.rt",
          "evaluation": ROOT / "experiments" / "aesthetic" / "scenes" / "metal_eval.rt"}
ROIS = {"tuning": (.51, .08, .68, .31), "evaluation": (.39, .18, .62, .57)}


def roi_mask(width, height, normalized):
    x0, y0, x1, y1 = normalized
    mask = np.zeros((height, width), dtype=bool)
    mask[round(y0 * height):round(y1 * height), round(x0 * width):round(x1 * width)] = True
    return mask


def rmse(a, b, mask=None):
    diff = a - b
    if mask is not None:
        diff = diff[mask]
    return float(np.sqrt(np.mean(diff * diff)))


def sample_metrics(linear, mask):
    code = display(linear, exposure=1.0, tone_map="reinhard-luminance")
    visible = srgb_decode(code)
    lum = visible @ LUMA
    return {"metal_roi_mean_luminance": float(lum[mask].mean()),
            "metal_roi_p95_luminance": float(np.percentile(lum[mask], 95)),
            "metal_roi_p99_luminance": float(np.percentile(lum[mask], 99)),
            "metal_roi_white_clip_fraction": float(np.any(code[mask] >= 254, axis=1).mean()),
            "whole_white_clip_fraction": float(np.any(code >= 254, axis=2).mean())}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--renderer", default=str(ROOT / "build" / "rt_render.exe"))
    p.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "metal-angle-holdout-pilot"))
    p.add_argument("--width", type=int, default=160)
    p.add_argument("--spp-low", type=int, default=64)
    p.add_argument("--spp-high", type=int, default=128)
    p.add_argument("--spp-reference", type=int, default=256)
    p.add_argument("--seed", type=int, default=20261240)
    p.add_argument("--angle-deg", type=float, default=20.0)
    p.add_argument("--depth", type=int, default=6)
    args = p.parse_args()
    renderer, output = Path(args.renderer).resolve(), Path(args.output).resolve()
    if not renderer.is_file() or any(not path.is_file() for path in SCENES.values()):
        p.error("renderer and tuning/holdout scenes must exist")
    if args.width < 32 or min(args.spp_low, args.spp_high, args.spp_reference, args.depth) < 1:
        p.error("width, spp and depth must be positive")
    if not (args.spp_low < args.spp_high <= args.spp_reference):
        p.error("expected low spp < high spp <= reference spp")
    if output.exists() and any(output.iterdir()):
        p.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    dirs = {name: output / name for name in ("scenes", "pfm", "images")}
    for directory in dirs.values():
        directory.mkdir(exist_ok=True)
    seeds = [args.seed, args.seed + 1, args.seed + 2, args.seed + 3]
    report = {"study": "metal light-angle holdout and same-time spp control",
              "renderer": str(renderer), "roles": {"tuning": str(SCENES["tuning"]),
                                                       "evaluation": str(SCENES["evaluation"])},
              "evaluation_scene_used_for_tuning": False,
              "settings": {"resolution": None, "spp_low": args.spp_low, "spp_high": args.spp_high,
                           "spp_reference": args.spp_reference, "seeds": seeds, "depth": args.depth,
                           "angle_deg": args.angle_deg, "exposure_ev": 0.0,
                           "display_transform": "reinhard-luminance", "seed_control": "same seed paired across base and angle"},
              "human_preference": "not measured; ROI and noise metrics do not establish preferred material appearance",
              "scenes": {}, "time_control": {}, "render_wall_seconds": {}}
    all_render_data = {}
    for role, scene_path in SCENES.items():
        parsed = reference.read_scene(scene_path)
        height = max(1, round(args.width * parsed["size"][1] / parsed["size"][0]))
        report["settings"]["resolution"] = [args.width, height]
        roi = roi_mask(args.width, height, ROIS[role])
        src = scene_path.read_text(encoding="utf-8-sig")
        base_text, base_geom = edit_scene(src, args.width, height, 0.0)
        angle_text, angle_geom = edit_scene(src, args.width, height, args.angle_deg)
        role_data = {"roi_normalized": list(ROIS[role]), "light_geometry": {"base": base_geom, "angle": angle_geom},
                     "renders": {}, "paired_angle_effect": {}, "noise": {}, "equal_time_spp_control": {}}
        images = {}
        for variant, text in (("base", base_text), ("angle", angle_text)):
            for spp, seed, label in ((args.spp_low, seeds[0], "low_a"),
                                     (args.spp_low, seeds[1], "low_b"),
                                     (args.spp_high, seeds[2], "high_single")):
                name = f"{role}-{variant}-{label}"
                scene_file = dirs["scenes"] / f"{name}.rt"
                pfm_file = dirs["pfm"] / f"{name}.pfm"
                scene_file.write_text(text, encoding="utf-8")
                start = time.perf_counter()
                proc = subprocess.run([str(renderer), str(scene_file), str(pfm_file), str(spp), str(seed), str(args.depth)],
                                      text=True, capture_output=True)
                seconds = time.perf_counter() - start
                if proc.returncode:
                    raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
                data = reference.read_pfm(pfm_file).astype(np.float64)
                images[name] = data
                role_data["renders"][name] = {"spp": spp, "seed": seed,
                    "wall_seconds": seconds, "scene": str(scene_file.relative_to(output)),
                    "pfm": str(pfm_file.relative_to(output)), "stdout": proc.stdout.strip(),
                    "metrics": sample_metrics(data, roi)}
                report["render_wall_seconds"][name] = seconds
        ref_name = f"{role}-base-reference"
        ref_scene_file = dirs["scenes"] / f"{ref_name}.rt"
        ref_pfm_file = dirs["pfm"] / f"{ref_name}.pfm"
        ref_scene_file.write_text(base_text, encoding="utf-8")
        start = time.perf_counter()
        proc = subprocess.run([str(renderer), str(ref_scene_file), str(ref_pfm_file), str(args.spp_reference), str(seeds[3]), str(args.depth)],
                              text=True, capture_output=True)
        seconds = time.perf_counter() - start
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
        reference_image = reference.read_pfm(ref_pfm_file).astype(np.float64)
        images[ref_name] = reference_image
        role_data["renders"][ref_name] = {"spp": args.spp_reference, "seed": seeds[3], "wall_seconds": seconds,
            "scene": str(ref_scene_file.relative_to(output)), "pfm": str(ref_pfm_file.relative_to(output)),
            "stdout": proc.stdout.strip(), "metrics": sample_metrics(reference_image, roi),
            "role": "noise comparison reference, not ground truth"}
        report["render_wall_seconds"][ref_name] = seconds

        to_display = {name: srgb_decode(display(data, exposure=1.0, tone_map="reinhard-luminance"))
                      for name, data in images.items()}
        for label in ("low_a", "low_b", "high_single"):
            base_name, angle_name = f"{role}-base-{label}", f"{role}-angle-{label}"
            b, a = to_display[base_name], to_display[angle_name]
            role_data["paired_angle_effect"][label] = {
                "metal_roi_mean_luminance_delta_angle_minus_base": float((b[roi] @ LUMA).mean() - (a[roi] @ LUMA).mean()) * -1.0,
                "metal_roi_display_linear_rmse_base_vs_angle": rmse(b, a, roi),
                "whole_display_linear_rmse_base_vs_angle": rmse(b, a),
            }
        base_a, base_b = to_display[f"{role}-base-low_a"], to_display[f"{role}-base-low_b"]
        angle_a, angle_b = to_display[f"{role}-angle-low_a"], to_display[f"{role}-angle-low_b"]
        role_data["noise"] = {"base_low_seed_rmse_roi": rmse(base_a, base_b, roi),
                               "angle_low_seed_rmse_roi": rmse(angle_a, angle_b, roi),
                               "paired_angle_effect_vs_base_noise": float(role_data["paired_angle_effect"]["low_a"]["metal_roi_display_linear_rmse_base_vs_angle"] /
                                                                            max(rmse(base_a, base_b, roi), 1e-12))}
        avg_low = .5 * (images[f"{role}-base-low_a"] + images[f"{role}-base-low_b"])
        high = images[f"{role}-base-high_single"]
        ref_display = to_display[ref_name]
        avg_low_display = srgb_decode(display(avg_low, exposure=1.0, tone_map="reinhard-luminance"))
        high_display = to_display[f"{role}-base-high_single"]
        low_a_display = to_display[f"{role}-base-low_a"]
        role_data["equal_time_spp_control"] = {
            "low_total_wall_seconds_two_renders": role_data["renders"][f"{role}-base-low_a"]["wall_seconds"] + role_data["renders"][f"{role}-base-low_b"]["wall_seconds"],
            "high_single_wall_seconds": role_data["renders"][f"{role}-base-high_single"]["wall_seconds"],
            "reference_wall_seconds": seconds,
            "low_single_vs_reference_rmse_roi": rmse(low_a_display, ref_display, roi),
            "average_two_low_vs_reference_rmse_roi": rmse(avg_low_display, ref_display, roi),
            "single_high_vs_reference_rmse_roi": rmse(high_display, ref_display, roi),
            "average_two_low_vs_reference_rmse_whole": rmse(avg_low_display, ref_display),
            "single_high_vs_reference_rmse_whole": rmse(high_display, ref_display),
            "interpretation": "64 spp x 2 independent renders and one 128 spp render have similar wall budgets; 256 spp reference is a noisy comparator, not ground truth",
        }
        candidates = {"base-low": images[f"{role}-base-low_a"], "angle-low": images[f"{role}-angle-low_a"],
                      "base-high": images[f"{role}-base-high_single"], "angle-high": images[f"{role}-angle-high_single"],
                      "base-reference": reference_image}
        for label, linear in candidates.items():
            image_path = dirs["images"] / f"{role}-{label}.png"
            Image.fromarray(display(linear, exposure=1.0, tone_map="reinhard-luminance")).save(image_path)
            role_data.setdefault("representative_images", {})[label] = str(image_path.relative_to(output))
        report["scenes"][role] = role_data
        all_render_data[role] = role_data

    width, height = args.width, report["settings"]["resolution"][1]
    sheet = Image.new("RGB", (width * 5, (height + 20) * 2), (30, 32, 36))
    draw = ImageDraw.Draw(sheet)
    labels = ("base 64 spp", "angle 64 spp", "base 128 spp", "angle 128 spp", "base 256 ref")
    names = ("base-low", "angle-low", "base-high", "angle-high", "base-reference")
    for row, role in enumerate(("tuning", "evaluation")):
        for col, name in enumerate(names):
            image_path = output / report["scenes"][role]["representative_images"][name]
            with Image.open(image_path) as im:
                image = im.copy()
            x, y = col * width, row * (height + 20)
            draw.text((x + 3, y + 3), f"{role} / {labels[col]}", fill=(240, 240, 240))
            sheet.paste(image, (x, y + 20))
    sheet.save(output / "contact-sheet.png")
    # Equal-time summary is scene-specific; the holdout values are reported without tuning.
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "scenes": len(SCENES), "renders": len(report["render_wall_seconds"]),
                      "width": args.width, "spp": [args.spp_low, args.spp_high, args.spp_reference]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
