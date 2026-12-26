#!/usr/bin/env python3
"""Measure fixed-exposure tone curves and fixed-curve exposure on two scenes."""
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
import reference  # noqa: E402
from preview import display  # noqa: E402


MASK_POLYGONS = {
    # Hand-drawn normalized screen-space silhouettes; these deliberately include a little edge background.
    "tuning": [(0.24, 0.82), (0.27, 0.55), (0.35, 0.37), (0.42, 0.24),
               (0.55, 0.18), (0.70, 0.28), (0.82, 0.51), (0.79, 0.77), (0.67, 0.87), (0.34, 0.87)],
    "evaluation": [(0.25, 0.82), (0.28, 0.57), (0.38, 0.42), (0.45, 0.27),
                   (0.59, 0.24), (0.75, 0.37), (0.83, 0.62), (0.78, 0.82), (0.64, 0.88), (0.34, 0.87)],
}
TONES = ("linear", "reinhard", "reinhard-luminance")
LUMA = np.array([0.2126, 0.7152, 0.0722])


def make_mask(role, width, height, path):
    mask = Image.new("1", (width, height), 0)
    points = [(round(x * (width - 1)), round(y * (height - 1))) for x, y in MASK_POLYGONS[role]]
    ImageDraw.Draw(mask).polygon(points, fill=1)
    mask.save(path)
    return np.asarray(mask, dtype=bool)


def srgb_decode(rgb8):
    x = rgb8.astype(np.float64) / 255.0
    return np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)


def hue(rgb):
    mx = np.max(rgb, axis=-1)
    mn = np.min(rgb, axis=-1)
    delta = mx - mn
    out = np.zeros(mx.shape, dtype=np.float64)
    valid = delta > 1e-8
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    m = valid & (mx == r)
    out[m] = ((g[m] - b[m]) / delta[m]) % 6
    m = valid & (mx == g)
    out[m] = (b[m] - r[m]) / delta[m] + 2
    m = valid & (mx == b)
    out[m] = (r[m] - g[m]) / delta[m] + 4
    return out * 60.0, valid


def mapped_linear(linear_rgb, ev, tone):
    value = np.maximum(linear_rgb * (2.0 ** ev), 0.0)
    if tone == "reinhard":
        return value / (1.0 + value)
    if tone == "reinhard-luminance":
        lum = np.sum(value * LUMA, axis=-1, keepdims=True)
        return value / (1.0 + lum)
    return value


def measures(linear_rgb, encoded, mask, display_linear):
    mapped = display_linear
    display_linear = srgb_decode(encoded)
    input_h, input_valid = hue(np.maximum(linear_rgb, 0.0))
    output_h, output_valid = hue(display_linear)
    hue_valid = mask & input_valid & output_valid
    hue_delta = np.abs((output_h - input_h + 180.0) % 360.0 - 180.0)
    out = {}
    for label, region in (("whole", np.ones(mask.shape, dtype=bool)), ("subject_mask", mask)):
        lum = display_linear @ LUMA
        values = display_linear[region]
        pixels = encoded[region]
        out[label] = {
            "pixel_fraction": float(region.mean()),
            "mean_display_luminance": float(lum[region].mean()),
            "luminance_p01_p50_p99": [float(x) for x in np.percentile(lum[region], [1, 50, 99])],
            "mean_rgb_linear": [float(x) for x in values.mean(axis=0)],
            "mean_chroma_proxy": float(np.mean(np.max(values, axis=1) - np.min(values, axis=1))),
            "white_clipped_pixel_fraction": float(np.any(pixels >= 254, axis=1).mean()),
            "black_crushed_pixel_fraction": float(np.all(pixels <= 1, axis=1).mean()),
            "pre_srgb_range_overflow_pixel_fraction": float(
                np.any((mapped[region] < 0.0) | (mapped[region] > 1.0), axis=1).mean()),
        }
    out["subject_mask"]["mean_hue_shift_degrees"] = float(hue_delta[hue_valid].mean()) if np.any(hue_valid) else None
    out["subject_mask"]["hue_sample_fraction"] = float(hue_valid.sum() / max(1, mask.sum()))
    return out


def transform(linear_rgb, ev, tone):
    started = time.perf_counter()
    encoded = display(linear_rgb, exposure=2.0 ** ev, tone_map=tone)
    return encoded, time.perf_counter() - started


def meter_ev(linear_rgb, region, target_luminance=0.18):
    lum = np.maximum(linear_rgb, 0.0) @ LUMA
    positive = lum[region & (lum > 0)]
    if positive.size == 0:
        return 0.0, 0.0
    geometric_mean = float(np.exp(np.mean(np.log(positive))))
    ev = float(np.log2(target_luminance / geometric_mean))
    return ev, geometric_mean


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer", default=str(ROOT / "build" / "rt_render.exe"))
    parser.add_argument("--tuning-scene", default=str(ROOT / "scenes" / "studio.rt"))
    parser.add_argument("--evaluation-scene", default=str(ROOT / "experiments" / "aesthetic" / "scenes" / "outdoor_eval.rt"))
    parser.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "tonemap-metering-pilot-v4"))
    parser.add_argument("--width", type=int, default=160)
    parser.add_argument("--spp", type=int, default=64)
    parser.add_argument("--seed", type=int, default=20261228)
    parser.add_argument("--depth", type=int, default=6)
    parser.add_argument("--exposure-alt-ev", type=float, default=1.0)
    args = parser.parse_args()
    renderer = Path(args.renderer).resolve()
    scenes = {"tuning": Path(args.tuning_scene).resolve(), "evaluation": Path(args.evaluation_scene).resolve()}
    output = Path(args.output).resolve()
    if not renderer.is_file() or any(not path.is_file() for path in scenes.values()):
        parser.error("renderer and both input scenes must exist")
    if args.width < 24 or args.spp < 1 or args.depth < 1 or not np.isfinite(args.exposure_alt_ev):
        parser.error("width >= 24, positive spp/depth and finite exposure EV required")
    if output.exists() and any(output.iterdir()):
        parser.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    dirs = {name: output / name for name in ("pfm", "scenes", "masks", "renders")}
    for directory in dirs.values():
        directory.mkdir(exist_ok=True)

    report = {"study": "tone-map and metering separation pilot", "renderer": str(renderer),
              "roles": {name: str(path) for name, path in scenes.items()},
              "evaluation_scene_used_for_tuning": False,
              "settings": {"width": args.width, "spp": args.spp, "seed": args.seed, "depth": args.depth,
                           "tone_maps": list(TONES), "fixed_exposure_ev": 0.0,
                           "exposure_comparison_ev": [0.0, args.exposure_alt_ev]},
              "scene_renders": {}, "measurements": {}, "double_application_test": {},
              "human_preference": "not measured; no preference inference is made from proxy metrics",
              "mask_method": "manual normalized screen-space polygons; coarse subject masks, not semantic segmentation"}
    for role, scene_path in scenes.items():
        parsed = reference.read_scene(scene_path)
        source_width, source_height = parsed["size"]
        height = max(1, round(args.width * source_height / source_width))
        text = scene_path.read_text(encoding="utf-8-sig")
        rewritten, replaced = [], 0
        for line in text.splitlines():
            before, marker, comment = line.partition("#")
            words = before.split()
            if words and words[0] == "size":
                rewritten.append(f"size {args.width} {height}" + (f" #{comment}" if marker else ""))
                replaced += 1
            else:
                rewritten.append(line)
        if replaced != 1:
            parser.error(f"{scene_path}: expected one size declaration")
        scene_out = dirs["scenes"] / f"{role}.rt"
        scene_out.write_text("\n".join(rewritten) + "\n", encoding="utf-8")
        pfm = dirs["pfm"] / f"{role}.pfm"
        start = time.perf_counter()
        run = subprocess.run([str(renderer), str(scene_out), str(pfm), str(args.spp), str(args.seed), str(args.depth)],
                             text=True, capture_output=True)
        elapsed = time.perf_counter() - start
        if run.returncode:
            raise RuntimeError(f"{role} render failed: {run.stderr.strip() or run.stdout.strip()}")
        linear_rgb = reference.read_pfm(pfm).astype(np.float64)
        if not np.isfinite(linear_rgb).all():
            raise RuntimeError(f"{role} PFM contains non-finite pixels")
        mask = make_mask(role, args.width, height, dirs["masks"] / f"{role}.png")
        report["scene_renders"][role] = {"wall_seconds": elapsed, "renderer_stdout": run.stdout.strip(),
                                         "resolution": [args.width, height], "pfm": str(pfm.relative_to(output))}
        role_metrics = {"tone_map_at_fixed_exposure": {}, "exposure_at_fixed_tone_map": {},
                        "metering_at_fixed_tone_map": {}}
        encoded_by_key = {}
        transform_times = {}
        for tone in TONES:
            encoded, seconds = transform(linear_rgb, 0.0, tone)
            encoded_by_key[(tone, 0.0)] = encoded
            transform_times[f"{tone}_ev0"] = seconds
            path = dirs["renders"] / f"{role}-{tone}-ev0.png"
            Image.fromarray(encoded).save(path)
            role_metrics["tone_map_at_fixed_exposure"][tone] = measures(
                linear_rgb, encoded, mask, mapped_linear(linear_rgb, 0.0, tone))
        for tone in ("reinhard", "reinhard-luminance"):
            for ev in (0.0, args.exposure_alt_ev):
                key = (tone, ev)
                if key not in encoded_by_key:
                    encoded, seconds = transform(linear_rgb, ev, tone)
                    encoded_by_key[key] = encoded
                    transform_times[f"{tone}_ev{ev:+.2f}"] = seconds
                    path = dirs["renders"] / f"{role}-{tone}-ev{ev:+.2f}.png"
                    Image.fromarray(encoded).save(path)
                if ev != 0.0:
                    role_metrics["exposure_at_fixed_tone_map"][tone] = measures(
                        linear_rgb, encoded_by_key[key], mask, mapped_linear(linear_rgb, ev, tone))
        for strategy, region in (("whole_frame", np.ones(mask.shape, dtype=bool)), ("subject_mask_priority", mask)):
            ev, geometric_mean = meter_ev(linear_rgb, region)
            encoded, seconds = transform(linear_rgb, ev, "reinhard-luminance")
            path = dirs["renders"] / f"{role}-meter-{strategy}-reinhard-luminance.png"
            Image.fromarray(encoded).save(path)
            role_metrics["metering_at_fixed_tone_map"][strategy] = {
                "tone_map": "reinhard-luminance", "target_geometric_mean_luminance": 0.18,
                "input_geometric_mean_luminance": geometric_mean, "computed_exposure_ev": ev,
                "transform_wall_seconds": seconds,
                "measurements": measures(linear_rgb, encoded, mask,
                                          mapped_linear(linear_rgb, ev, "reinhard-luminance")),
            }
        role_metrics["transform_wall_seconds"] = transform_times
        report["measurements"][role] = role_metrics

        # Simulate the common mistake of treating a displayed PNG as linear input and tone-mapping again.
        for tone in ("reinhard", "reinhard-luminance"):
            first = encoded_by_key[(tone, 0.0)]
            second_input = srgb_decode(first)
            second = display(second_input, exposure=1.0, tone_map=tone)
            delta = np.abs(first.astype(np.int16) - second.astype(np.int16))
            report["double_application_test"].setdefault(role, {})[tone] = {
                "mean_absolute_code_value_delta": float(delta.mean()),
                "max_code_value_delta": int(delta.max()),
                "fraction_changed_pixels": float(np.any(delta != 0, axis=2).mean()),
                "interpretation": "second application darkens/compresses the already mapped image; keep display transform single-pass",
            }
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "scenes": len(scenes), "renders": len(scenes),
                      "tone_maps": len(TONES), "width": args.width}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
