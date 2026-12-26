#!/usr/bin/env python3
"""Separate physical key-light angle changes from display-stage multiscale contrast."""
import argparse
import json
from pathlib import Path
import subprocess
import time

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "tools"))
import reference  # noqa: E402
from preview import display  # noqa: E402

LUMA = np.array([0.2126, 0.7152, 0.0722])


def edit_scene(source, width, height, tilt_deg):
    lines = source.splitlines()
    key_quad = key_material = None
    size_count = 0
    for i, line in enumerate(lines):
        words = line.split("#", 1)[0].split()
        if words and words[0] == "size":
            lines[i] = f"size {width} {height}"
            size_count += 1
        elif words[:2] == ["material", "key"]:
            key_material = np.array([float(x) for x in words[3:6]])
        elif len(words) == 11 and words[:2] == ["quad", "key"]:
            key_quad = (i, words)
    if size_count != 1 or key_quad is None or key_material is None:
        raise ValueError("studio scene must contain one size, key material and key quad")
    idx, words = key_quad
    corner = np.array([float(x) for x in words[2:5]])
    u = np.array([float(x) for x in words[5:8]])
    v = np.array([float(x) for x in words[8:11]])
    area_before = float(np.linalg.norm(np.cross(u, v)))
    theta = np.radians(-tilt_deg)  # tilt key normal toward the scene/camera side
    rot_x = np.array([[1., 0., 0.], [0., np.cos(theta), -np.sin(theta)], [0., np.sin(theta), np.cos(theta)]])
    center = corner + .5 * (u + v)
    u2, v2 = rot_x @ u, rot_x @ v
    corner2 = center - .5 * (u2 + v2)
    values = np.concatenate((corner2, u2, v2))
    lines[idx] = "quad key " + " ".join(format(float(x), ".9g") for x in values)
    area_after = float(np.linalg.norm(np.cross(u2, v2)))
    return "\n".join(lines) + "\n", {"key_emission_rgb": [float(x) for x in key_material],
        "key_area_before": area_before, "key_area_after": area_after,
        "area_relative_error": (area_after - area_before) / area_before if area_before else None,
        "light_center_before": [float(x) for x in corner + .5 * (u + v)],
        "light_center_after": [float(x) for x in corner2 + .5 * (u2 + v2)],
        "tilt_deg": float(tilt_deg)}


def gaussian_kernel(sigma):
    radius = max(1, int(np.ceil(3 * sigma)))
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    kernel = np.exp(-.5 * (x / sigma) ** 2)
    return kernel / kernel.sum()


def blur_axis(image, kernel, axis):
    radius = len(kernel) // 2
    padded = np.pad(image, [(radius, radius) if dim == axis else (0, 0) for dim in range(image.ndim)], mode="reflect")
    result = np.zeros_like(image, dtype=np.float64)
    for i, weight in enumerate(kernel):
        if axis == 0:
            result += weight * padded[i:i + image.shape[0], :]
        else:
            result += weight * padded[:, i:i + image.shape[1]]
    return result


def gaussian_blur(image, sigma):
    kernel = gaussian_kernel(sigma)
    return blur_axis(blur_axis(image, kernel, 1), kernel, 0)


def multiscale_contrast(display_linear, fine_gain, coarse_gain, sigma_fine=1.0, sigma_coarse=4.0):
    y = np.maximum(display_linear @ LUMA, 0.0)
    low = gaussian_blur(y, sigma_fine)
    lower = gaussian_blur(y, sigma_coarse)
    detail = fine_gain * (y - low) + coarse_gain * (low - lower)
    y2 = y + detail
    out_of_range = (y2 < 0.0) | (y2 > 1.0)
    scale = np.zeros_like(y)
    np.divide(y2, y, out=scale, where=y > 1e-8)
    adjusted = np.clip(display_linear * scale[..., None], 0.0, 1.0)
    return adjusted, {"mean_abs_detail_delta": float(np.mean(np.abs(detail))),
                      "preclip_out_of_range_pixel_fraction": float(out_of_range.mean()),
                      "preclip_y_min_max": [float(y2.min()), float(y2.max())],
                      "fine_gain": fine_gain, "coarse_gain": coarse_gain,
                      "sigma_fine_px": sigma_fine, "sigma_coarse_px": sigma_coarse}


def rgb_to_srgb_code(linear):
    x = np.clip(linear, 0.0, 1.0)
    return np.uint8(np.clip(np.where(x <= .0031308, 12.92*x, 1.055*np.power(x, 1/2.4)-.055) * 255 + .5, 0, 255))


def srgb_decode(code):
    x = np.asarray(code, dtype=np.float64) / 255.0
    return np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)


def noise_stats(a, b, roi=None):
    diff = a - b
    if roi is not None:
        diff = diff[roi]
    return {"repeat_seed_rmse_display_linear": float(np.sqrt(np.mean(diff * diff))),
            "repeat_seed_mean_abs_display_linear": float(np.mean(np.abs(diff)))}


def metrics(code, metal_roi, detail=None):
    code = np.asarray(code, dtype=np.uint8)
    srgb = code.astype(np.float64) / 255.0
    linear = np.where(srgb <= .04045, srgb / 12.92, ((srgb + .055) / 1.055) ** 2.4)
    lum = linear @ LUMA
    return {"whole_mean_luminance": float(lum.mean()),
            "metal_roi_mean_luminance": float(lum[metal_roi].mean()),
            "metal_roi_luminance_p50_p95_p99": [float(x) for x in np.percentile(lum[metal_roi], [50, 95, 99])],
            "metal_roi_white_clip_fraction": float(np.any(code[metal_roi] >= 254, axis=1).mean()),
            "whole_white_clip_fraction": float(np.any(code >= 254, axis=2).mean()),
            "metal_roi_black_crush_fraction": float(np.all(code[metal_roi] <= 1, axis=1).mean()),
            "contrast_filter": detail}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scene", default=str(ROOT / "scenes" / "studio.rt"))
    p.add_argument("--renderer", default=str(ROOT / "build" / "rt_render.exe"))
    p.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "metal-angle-contrast-pilot-v4"))
    p.add_argument("--width", type=int, default=160)
    p.add_argument("--spp", type=int, default=128)
    p.add_argument("--seed", type=int, default=20261232)
    p.add_argument("--depth", type=int, default=6)
    p.add_argument("--light-tilt-deg", type=float, default=20.0)
    p.add_argument("--fine-gain", type=float, default=.25)
    p.add_argument("--coarse-gain", type=float, default=.15)
    p.add_argument("--failure-fine-gain", type=float, default=1.5)
    p.add_argument("--failure-coarse-gain", type=float, default=.75)
    args = p.parse_args()
    scene_path, renderer, output = Path(args.scene).resolve(), Path(args.renderer).resolve(), Path(args.output).resolve()
    if not scene_path.is_file() or not renderer.is_file():
        p.error("scene and renderer must exist")
    if args.width < 32 or args.spp < 1 or args.depth < 1 or not (0 < args.light_tilt_deg < 80):
        p.error("invalid width, spp, depth or light tilt")
    if output.exists() and any(output.iterdir()):
        p.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    for name in ("scenes", "pfm", "images"):
        (output / name).mkdir(exist_ok=True)
    parsed = reference.read_scene(scene_path)
    h = max(1, round(args.width * parsed["size"][1] / parsed["size"][0]))
    source = scene_path.read_text(encoding="utf-8-sig")
    base_scene, base_flux = edit_scene(source, args.width, h, 0.0)
    angle_scene, angle_flux = edit_scene(source, args.width, h, args.light_tilt_deg)
    scene_text = {"base": base_scene, "angle_tilt": angle_scene}
    seeds = [args.seed, args.seed + 1]
    renders = {}
    report = {"study": "metal light-angle and display multiscale contrast pilot",
              "scene": str(scene_path), "renderer": str(renderer),
              "roles": {"tuning": "studio scene only; evaluation scene not used in this pilot"},
              "settings": {"resolution": [args.width, h], "spp": args.spp, "seeds": seeds,
                           "depth": args.depth, "display_exposure_ev": 0.0,
                           "tone_map": "reinhard-luminance", "metal_roi_normalized": [0.51, 0.08, 0.68, 0.31],
                           "light_tilt_deg": args.light_tilt_deg,
                           "contrast": {"fine_sigma_px": 1.0, "coarse_sigma_px": 4.0,
                                        "fine_gain": args.fine_gain, "coarse_gain": args.coarse_gain},
                           "failure_contrast": {"fine_gain": args.failure_fine_gain, "coarse_gain": args.failure_coarse_gain}},
              "physical_light_geometry": {"base": base_flux, "angle_tilt": angle_flux},
              "human_preference": "not measured; sharpness, saturation and noise metrics do not establish preference",
              "render_wall_seconds": {}, "candidates": {}, "noise_repeat_seed": {},
              "failure_case": "large multiscale gains amplify Monte Carlo differences and can make specular highlights clip or create halos"}
    for variant, text in scene_text.items():
        for seed in seeds:
            name = f"{variant}-seed{seed}"
            scene_file = output / "scenes" / f"{name}.rt"
            pfm_file = output / "pfm" / f"{name}.pfm"
            scene_file.write_text(text, encoding="utf-8")
            start = time.perf_counter()
            proc = subprocess.run([str(renderer), str(scene_file), str(pfm_file), str(args.spp), str(seed), str(args.depth)],
                                  text=True, capture_output=True)
            elapsed = time.perf_counter() - start
            if proc.returncode:
                raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
            renders[name] = reference.read_pfm(pfm_file).astype(np.float64)
            report["render_wall_seconds"][name] = {"wall_seconds": elapsed, "stdout": proc.stdout.strip()}
    metal_roi = np.zeros((h, args.width), dtype=bool)
    x0, y0, x1, y1 = .51, .08, .68, .31
    metal_roi[round(y0*h):round(y1*h), round(x0*args.width):round(x1*args.width)] = True
    displayed = {name: display(pfm, exposure=1.0, tone_map="reinhard-luminance") for name, pfm in renders.items()}
    base_a, base_b = renders[f"base-seed{seeds[0]}"], renders[f"base-seed{seeds[1]}"]
    angle_a, angle_b = renders[f"angle_tilt-seed{seeds[0]}"], renders[f"angle_tilt-seed{seeds[1]}"]
    base_disp_a, base_disp_b = srgb_decode(displayed[f"base-seed{seeds[0]}"]), srgb_decode(displayed[f"base-seed{seeds[1]}"])
    angle_disp_a, angle_disp_b = srgb_decode(displayed[f"angle_tilt-seed{seeds[0]}"]), srgb_decode(displayed[f"angle_tilt-seed{seeds[1]}"])
    report["noise_repeat_seed"] = {"base": {"whole": noise_stats(base_disp_a, base_disp_b),
                                              "metal_roi": noise_stats(base_disp_a, base_disp_b, metal_roi)},
                                   "angle_tilt": {"whole": noise_stats(angle_disp_a, angle_disp_b),
                                                  "metal_roi": noise_stats(angle_disp_a, angle_disp_b, metal_roi)},
                                   "display_multiscale": {}, "failure_high_contrast": {}}
    angle_effect = noise_stats(base_disp_a, angle_disp_a)
    angle_effect["metal_roi"] = noise_stats(base_disp_a, angle_disp_a, metal_roi)
    angle_effect["metal_roi_signal_to_base_noise_ratio"] = float(
        angle_effect["metal_roi"]["repeat_seed_rmse_display_linear"] /
        max(report["noise_repeat_seed"]["base"]["metal_roi"]["repeat_seed_rmse_display_linear"], 1e-12))
    report["physical_angle_effect_same_seed"] = angle_effect

    candidates = {}
    for name, source_code in (("physical_base", displayed[f"base-seed{seeds[0]}"]),
                              ("physical_light_angle", displayed[f"angle_tilt-seed{seeds[0]}"])):
        path = output / "images" / f"{name}.png"
        start = time.perf_counter()
        Image.fromarray(source_code).save(path)
        candidates[name] = (source_code, None, time.perf_counter() - start, path)
    for label, gains in (("display_multiscale", (args.fine_gain, args.coarse_gain)),
                         ("failure_high_contrast", (args.failure_fine_gain, args.failure_coarse_gain))):
        start = time.perf_counter()
        changed, detail = multiscale_contrast(base_disp_a, *gains)
        code = rgb_to_srgb_code(changed)
        path = output / "images" / f"{label}.png"
        Image.fromarray(code).save(path)
        candidates[label] = (code, detail, time.perf_counter() - start, path)
        changed_b, _ = multiscale_contrast(base_disp_b, *gains)
        report["noise_repeat_seed"][label] = {
            "whole": noise_stats(changed, changed_b),
            "metal_roi": noise_stats(changed, changed_b, metal_roi),
            "noise_rmse_ratio_vs_base": float(noise_stats(changed, changed_b, metal_roi)["repeat_seed_rmse_display_linear"] /
                                                       max(noise_stats(base_disp_a, base_disp_b, metal_roi)["repeat_seed_rmse_display_linear"], 1e-12)),
        }
    for name, (code, detail, processing_seconds, path) in candidates.items():
        report["candidates"][name] = {"image": str(path.relative_to(output)),
                                      "processing_wall_seconds_including_png_write": processing_seconds,
                                      "metrics": metrics(code, metal_roi, detail)}
    thumb_w, thumb_h = args.width, h
    sheet = Image.new("RGB", (thumb_w * 4, (thumb_h + 22) * 1), (30, 32, 36))
    labels = ("physical base", "key tilt", "display multiscale", "failure high gain")
    draw = ImageDraw.Draw(sheet)
    for i, name in enumerate(candidates):
        im = Image.open(candidates[name][3])
        x = i * thumb_w
        draw.text((x + 2, 2), labels[i], fill=(240, 240, 240))
        sheet.paste(im, (x, 22))
    sheet.save(output / "contact-sheet.png")
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "renders": len(renders), "candidates": len(candidates),
                      "resolution": [args.width, h], "seeds": seeds}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
