#!/usr/bin/env python3
"""Compare display-stage OKLab hue grades while protecting neutral and warm colors."""
import argparse
import json
from pathlib import Path
import time

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import reference  # noqa: E402
from preview import display  # noqa: E402
from oklab_grading import color_protection_masks, linear_srgb_to_oklab, oklab_to_linear_srgb, rotate_eligible_hues, srgb_decode, srgb_encode  # noqa: E402

DEFAULT_ROOT = ROOT / "results" / "aesthetic" / "composition-mask-pilot-v6"


def grade(base_linear, shift_deg, chroma_scale, neutral, warm, eligible):
    lab = linear_srgb_to_oklab(base_linear)
    changed = rotate_eligible_hues(lab, shift_deg, chroma_scale, eligible)
    protected = neutral | warm
    changed[protected] = lab[protected]
    unbounded = oklab_to_linear_srgb(changed)
    overflow_pixels = np.any((unbounded < 0.0) | (unbounded > 1.0), axis=2)
    clipped = np.clip(unbounded, 0.0, 1.0)
    return srgb_encode(clipped), changed, overflow_pixels, unbounded


def delta_e(lab_a, lab_b):
    return np.linalg.norm(lab_a - lab_b, axis=2) * 100.0


def metrics(base_lab, candidate_lab, neutral, warm, subject, overflow, unclamped, code):
    d = delta_e(base_lab, candidate_lab)
    candidate_hue = np.mod(np.degrees(np.arctan2(candidate_lab[..., 2], candidate_lab[..., 1])), 360)
    chroma = np.hypot(candidate_lab[..., 1], candidate_lab[..., 2])
    chromatic = chroma > .025
    hist, _ = np.histogram(candidate_hue[chromatic], bins=np.linspace(0, 360, 13))
    rgb = srgb_decode(code)
    out_channels = (unclamped < 0.0) | (unclamped > 1.0)
    return {
        "delta_e_oklab_mean": float(d.mean()), "delta_e_oklab_p95": float(np.percentile(d, 95)),
        "neutral_protected_pixels": int(neutral.sum()),
        "neutral_delta_e_mean": float(d[neutral].mean()) if neutral.any() else 0.0,
        "warm_color_protected_pixels": int(warm.sum()),
        "warm_color_delta_e_mean": float(d[warm].mean()) if warm.any() else 0.0,
        "subject_mask_delta_e_mean": float(d[subject].mean()),
        "subject_mask_chroma_mean": float(chroma[subject].mean()),
        "background_chroma_mean": float(chroma[~subject].mean()),
        "out_of_srgb_gamut_pixel_fraction": float(overflow.mean()),
        "out_of_srgb_gamut_channel_fraction": float(out_channels.mean()),
        "clipped_output_channel_fraction": float(np.mean((code == 0) | (code == 255))),
        "mean_display_rgb_linear": [float(x) for x in rgb.mean(axis=(0, 1))],
        "hue_histogram_30deg_bins_chromatic_pixels": [int(x) for x in hist],
        "hue_histogram_total_chromatic_pixels": int(chromatic.sum()),
        "metric_note": "OKLab delta E is 100 times Euclidean OKLab distance; gamut rates are before and after sRGB clipping",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tuning-pfm", default=str(DEFAULT_ROOT / "pfm" / "tuning-base.pfm"))
    p.add_argument("--evaluation-pfm", default=str(DEFAULT_ROOT / "pfm" / "evaluation-base.pfm"))
    p.add_argument("--tuning-mask", default=str(DEFAULT_ROOT / "masks" / "tuning-base-native.png"))
    p.add_argument("--evaluation-mask", default=str(DEFAULT_ROOT / "masks" / "evaluation-base-native.png"))
    p.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "color-grading-pilot"))
    p.add_argument("--analogous-shift-deg", type=float, default=20.0)
    p.add_argument("--complementary-shift-deg", type=float, default=180.0)
    p.add_argument("--failure-chroma-scale", type=float, default=1.35)
    p.add_argument("--neutral-chroma", type=float, default=0.025)
    p.add_argument("--warm-chroma", type=float, default=0.06)
    p.add_argument("--warm-hue-low", type=float, default=25.0)
    p.add_argument("--warm-hue-high", type=float, default=80.0)
    args = p.parse_args()
    if any(not np.isfinite(v) for v in (args.analogous_shift_deg, args.complementary_shift_deg,
                                        args.failure_chroma_scale, args.neutral_chroma, args.warm_chroma,
                                        args.warm_hue_low, args.warm_hue_high)):
        p.error("color parameters must be finite")
    inputs = {"tuning": (Path(args.tuning_pfm).resolve(), Path(args.tuning_mask).resolve()),
              "evaluation": (Path(args.evaluation_pfm).resolve(), Path(args.evaluation_mask).resolve())}
    if any(not item.is_file() for pair in inputs.values() for item in pair):
        p.error("fixed PFM and mask inputs are missing; generate composition-mask-pilot-v6 first")
    output = Path(args.output).resolve()
    if output.exists() and any(output.iterdir()):
        p.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    image_dir = output / "images"
    image_dir.mkdir(exist_ok=True)
    report = {"study": "display-stage OKLab color comparison", "scene_roles": {},
              "evaluation_scene_used_for_tuning": False,
              "settings": {"input_stage": "fixed linear PFM -> Reinhard luminance at EV 0 -> display-linear sRGB -> OKLab grade -> sRGB encode",
                           "display_transform": "reinhard-luminance", "exposure_ev": 0.0,
                           "analogous_hue_shift_deg": args.analogous_shift_deg,
                           "complementary_hue_shift_deg": args.complementary_shift_deg,
                           "failure_chroma_scale": args.failure_chroma_scale,
                           "neutral_chroma_threshold": args.neutral_chroma,
                           "protected_warm_hue_deg": [args.warm_hue_low, args.warm_hue_high],
                           "protected_warm_chroma_threshold": args.warm_chroma,
                           "grading_scope": "rotate hue only for chromatic pixels outside protected neutral and warm-hue masks"},
              "human_preference": "not measured; color-distance and gamut proxies are not preference judgments",
              "scenes": {}, "failure_case": "strong complementary hue rotation plus chroma scaling can push colors outside sRGB; simple clipping changes hue and saturation"}
    sheet_rows = []
    for role, (pfm, mask_path) in inputs.items():
        hdr = reference.read_pfm(pfm).astype(np.float64)
        h, w = hdr.shape[:2]
        mask = np.asarray(Image.open(mask_path).convert("L").resize((w, h), Image.Resampling.NEAREST)) >= 128
        base_code = display(hdr, exposure=1.0, tone_map="reinhard-luminance")
        base_linear = srgb_decode(base_code)
        base_lab = linear_srgb_to_oklab(base_linear)
        neutral, warm, chroma, hue = color_protection_masks(
            base_lab, args.neutral_chroma, (args.warm_hue_low, args.warm_hue_high), args.warm_chroma)
        eligible = ~(neutral | warm)
        specs = {"base": (0.0, 1.0), "analogous": (args.analogous_shift_deg, 1.0),
                 "complementary": (args.complementary_shift_deg, 1.0),
                 "failure_saturated_complementary": (args.complementary_shift_deg, args.failure_chroma_scale)}
        role_result = {"input_pfm": str(pfm), "input_mask": str(mask_path),
                       "protect_masks": {"neutral_fraction": float(neutral.mean()),
                                         "warm_hue_fraction": float(warm.mean()),
                                         "eligible_fraction": float(eligible.mean()),
                                         "subject_fraction": float(mask.mean())},
                       "candidates": {}}
        for name, (shift, scale) in specs.items():
            start = time.perf_counter()
            if name == "base":
                code, candidate_lab, overflow, unclamped = base_code, base_lab, np.zeros((h, w), bool), base_linear
            else:
                code, _, overflow, unclamped = grade(base_linear, shift, scale, neutral, warm, eligible)
                candidate_lab = linear_srgb_to_oklab(srgb_decode(code))
            path = image_dir / f"{role}-{name}.png"
            Image.fromarray(code).save(path)
            elapsed = time.perf_counter() - start
            role_result["candidates"][name] = {"hue_shift_deg": shift, "chroma_scale": scale,
                "processing_wall_seconds_including_png_write": elapsed, "image": str(path.relative_to(output)),
                "metrics": metrics(base_lab, candidate_lab, neutral, warm, mask, overflow, unclamped, code)}
        report["scenes"][role] = role_result
        sheet_rows.append((role, [Image.open(image_dir / f"{role}-{name}.png").copy()
                                  for name in ("base", "analogous", "complementary", "failure_saturated_complementary")]))
    first = sheet_rows[0][1][0]
    thumb_w, thumb_h = first.size
    sheet = Image.new("RGB", (thumb_w * 4, (thumb_h + 20) * 2), (32, 34, 38))
    draw = ImageDraw.Draw(sheet)
    labels = ("base", "analogous", "complementary", "failure: chroma x1.35")
    for row, (role, images) in enumerate(sheet_rows):
        for col, image in enumerate(images):
            x, y = col * thumb_w, row * (thumb_h + 20)
            draw.text((x + 3, y + 3), f"{role} / {labels[col]}", fill=(235, 235, 235))
            sheet.paste(image, (x, y + 20))
    sheet.save(output / "contact-sheet.png")
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "scenes": len(inputs), "candidates_per_scene": 4}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
