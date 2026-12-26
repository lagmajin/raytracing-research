#!/usr/bin/env python3
"""Compare whole-frame display exposure and mask-only background adjustments."""
import argparse
import json
from pathlib import Path
import time

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "tools"))
import reference  # noqa: E402
from preview import display  # noqa: E402

LUMA = np.array([0.2126, 0.7152, 0.0722])
DEFAULT_ROOT = ROOT / "results" / "aesthetic" / "composition-mask-pilot-v6"


def decode_srgb(rgb8):
    x = rgb8.astype(np.float64) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)


def edge_jumps(lum, mask):
    edges = []
    for a, b in ((mask[:, :-1], mask[:, 1:]), (mask[:-1, :], mask[1:, :])):
        crossing = a != b
        if a.shape[0] == lum.shape[0]:
            delta = np.abs(lum[:, :-1] - lum[:, 1:])
        else:
            delta = np.abs(lum[:-1, :] - lum[1:, :])
        edges.extend(delta[crossing].tolist())
    if not edges:
        return {"mean_abs_luminance_jump": 0.0, "p95_abs_luminance_jump": 0.0, "boundary_pairs": 0}
    return {"mean_abs_luminance_jump": float(np.mean(edges)),
            "p95_abs_luminance_jump": float(np.percentile(edges, 95)), "boundary_pairs": len(edges)}


def measure(encoded, mask):
    rgb8 = np.asarray(encoded, dtype=np.uint8)
    linear = decode_srgb(rgb8)
    lum = linear @ LUMA
    subject, background = lum[mask], lum[~mask]
    subject_rgb, background_rgb = linear[mask], linear[~mask]
    subject_mean, background_mean = float(subject.mean()), float(background.mean())
    pooled = np.sqrt(max(1e-12, .5 * (float(subject.var()) + float(background.var()))))
    return {
        "subject_pixels": int(mask.sum()), "background_pixels": int((~mask).sum()),
        "subject_mean_luminance": subject_mean, "background_mean_luminance": background_mean,
        "subject_background_michelson_contrast": float((subject_mean - background_mean) / max(1e-12, subject_mean + background_mean)),
        "subject_background_cnr_proxy": float(abs(subject_mean - background_mean) / pooled),
        "subject_background_mean_rgb_distance": float(np.linalg.norm(subject_rgb.mean(axis=0) - background_rgb.mean(axis=0))),
        "subject_mean_rgb_linear": [float(x) for x in subject_rgb.mean(axis=0)],
        "background_mean_rgb_linear": [float(x) for x in background_rgb.mean(axis=0)],
        "subject_white_clipped_pixel_fraction": float(np.any(rgb8[mask] >= 254, axis=1).mean()),
        "background_white_clipped_pixel_fraction": float(np.any(rgb8[~mask] >= 254, axis=1).mean()),
        "subject_black_crushed_pixel_fraction": float(np.all(rgb8[mask] <= 1, axis=1).mean()),
        "background_black_crushed_pixel_fraction": float(np.all(rgb8[~mask] <= 1, axis=1).mean()),
        "edge_boundary": edge_jumps(lum, mask),
        "saliency_proxy_note": "global mask contrast is a crude image statistic, not a saliency model, eye tracking or preference",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tuning-pfm", default=str(DEFAULT_ROOT / "pfm" / "tuning-base.pfm"))
    p.add_argument("--evaluation-pfm", default=str(DEFAULT_ROOT / "pfm" / "evaluation-base.pfm"))
    p.add_argument("--tuning-mask", default=str(DEFAULT_ROOT / "masks" / "tuning-base-native.png"))
    p.add_argument("--evaluation-mask", default=str(DEFAULT_ROOT / "masks" / "evaluation-base-native.png"))
    p.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "subject-separation-pilot"))
    p.add_argument("--exposure-ev", type=float, default=0.7)
    p.add_argument("--background-ev", type=float, default=-0.7)
    p.add_argument("--bright-background-ev", type=float, default=1.0)
    args = p.parse_args()
    sources = {"tuning": (Path(args.tuning_pfm).resolve(), Path(args.tuning_mask).resolve()),
               "evaluation": (Path(args.evaluation_pfm).resolve(), Path(args.evaluation_mask).resolve())}
    output = Path(args.output).resolve()
    if any(not pth.is_file() for pair in sources.values() for pth in pair):
        p.error("both fixed PFM images and masks must exist; generate composition-mask-pilot-v6 first")
    if not all(np.isfinite(v) for v in (args.exposure_ev, args.background_ev, args.bright_background_ev)):
        p.error("EV values must be finite")
    if output.exists() and any(output.iterdir()):
        p.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    image_dir = output / "images"
    mask_dir = output / "masks"
    image_dir.mkdir(exist_ok=True)
    mask_dir.mkdir(exist_ok=True)
    report = {"study": "subject separation by display and background adjustment",
              "scene_roles": {role: {"pfm": str(pfm), "mask": str(mask_path)}
                              for role, (pfm, mask_path) in sources.items()},
              "evaluation_scene_used_for_tuning": False,
              "settings": {"display_transform": "reinhard-luminance", "base_exposure_ev": 0.0,
                           "whole_frame_exposure_candidate_ev": args.exposure_ev,
                           "background_only_ev": args.background_ev,
                           "bright_background_failure_ev": args.bright_background_ev,
                           "mask_resize": "nearest-neighbor to fixed PFM dimensions",
                           "mask_source": "composition-mask-pilot-v6 native material-isolation masks"},
              "human_preference": "not measured; proxy metrics do not establish discoverability or preference",
              "processing": {}, "scenes": {},
              "failure_case": "strong positive background adjustment can reduce subject/background contrast or clip bright background; binary masks can create a visible edge boundary"}
    for role, (pfm_path, mask_path) in sources.items():
        linear = reference.read_pfm(pfm_path).astype(np.float64)
        if not np.isfinite(linear).all():
            p.error(f"{pfm_path}: PFM contains non-finite values")
        h, w = linear.shape[:2]
        mask_image = Image.open(mask_path).convert("L").resize((w, h), Image.Resampling.NEAREST)
        mask = np.asarray(mask_image, dtype=np.uint8) >= 128
        if mask.shape != (h, w) or mask.all() or not mask.any():
            p.error(f"{mask_path}: resized subject mask is empty, full-frame or mismatched")
        mask_image.save(mask_dir / f"{role}-mask-{w}x{h}.png")
        candidates = {
            "base": (linear, 0.0, "base"),
            "whole_exposure": (linear, args.exposure_ev, "whole_exposure"),
        }
        bg = linear.copy()
        bg[~mask] *= 2.0 ** args.background_ev
        candidates["background_darken"] = (bg, 0.0, "background_darken")
        bright = linear.copy()
        bright[~mask] *= 2.0 ** args.bright_background_ev
        candidates["failure_background_brighten"] = (bright, 0.0, "failure_background_brighten")
        scene_report = {}
        for name, (image, ev, _) in candidates.items():
            start = time.perf_counter()
            encoded = display(image, exposure=2.0 ** ev, tone_map="reinhard-luminance")
            out_path = image_dir / f"{role}-{name}.png"
            Image.fromarray(encoded).save(out_path)
            elapsed = time.perf_counter() - start
            scene_report[name] = {"image": str(out_path.relative_to(output)),
                                  "processing_wall_seconds_including_png_write": elapsed,
                                  "measurements": measure(encoded, mask)}
        report["scenes"][role] = scene_report
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "scenes": len(sources), "candidates_per_scene": 4,
                      "exposure_ev": args.exposure_ev, "background_ev": args.background_ev}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
