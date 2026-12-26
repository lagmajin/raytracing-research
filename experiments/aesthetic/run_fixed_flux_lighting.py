#!/usr/bin/env python3
"""Compare key-light direction and key/fill ratio with a fixed scene-unit flux proxy."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import reference  # noqa: E402
from preview import display  # noqa: E402

SCENES = {
    "tuning": {"key": "key", "key_quad": "key", "fill": "fill", "fill_quad": "fill"},
    "evaluation": {"key": "sun", "key_quad": "sun", "fill": "skyfill", "fill_quad": "skyfill"},
}
LUMA = np.array([0.2126, 0.7152, 0.0722])


def scene_edit(source, config, width, height, mode, angle_deg, key_factor):
    lines = source.splitlines()
    materials, quads = {}, {}
    for i, raw in enumerate(lines):
        words = raw.split("#", 1)[0].split()
        if words[:2] == ["material", config["key"]]:
            materials["key"] = (i, words)
        elif words[:2] == ["material", config["fill"]]:
            materials["fill"] = (i, words)
        elif len(words) == 11 and words[0] == "quad":
            if words[1] == config["key_quad"]:
                quads["key"] = (i, words)
            elif words[1] == config["fill_quad"]:
                quads["fill"] = (i, words)
    if set(materials) != {"key", "fill"} or set(quads) != {"key", "fill"}:
        raise ValueError("expected named key/fill light materials and quads")

    # Resize the capture only. Keep the camera and all non-light scene values unchanged.
    size_count = 0
    for i, raw in enumerate(lines):
        words = raw.split("#", 1)[0].split()
        if words and words[0] == "size":
            lines[i] = f"size {width} {height}"
            size_count += 1
    if size_count != 1:
        raise ValueError("expected one size declaration")

    key_rgb = np.array([float(x) for x in materials["key"][1][3:6]])
    fill_rgb = np.array([float(x) for x in materials["fill"][1][3:6]])
    key_edges = np.array([float(x) for x in quads["key"][1][5:11]]).reshape(2, 3)
    fill_edges = np.array([float(x) for x in quads["fill"][1][5:11]]).reshape(2, 3)
    key_area = float(np.linalg.norm(np.cross(key_edges[0], key_edges[1])))
    fill_area = float(np.linalg.norm(np.cross(fill_edges[0], fill_edges[1])))
    if key_area <= 0.0 or fill_area <= 0.0:
        raise ValueError("light quad has zero area")

    flux_before = key_area * key_rgb + fill_area * fill_rgb
    if mode == "intensity":
        new_key = key_rgb * key_factor
        new_fill = fill_rgb + (key_area / fill_area) * (key_rgb - new_key)
        if np.any(new_fill < 0):
            raise ValueError("key factor would require negative fill emission to conserve flux")
        for name, value in (("key", new_key), ("fill", new_fill)):
            idx, words = materials[name]
            comment = lines[idx].partition("#")
            lines[idx] = " ".join(words[:3] + [format(float(x), ".9g") for x in value] + words[6:]) + (" #" + comment[2] if comment[1] else "")
    elif mode in ("angle", "grazing"):
        degrees = angle_deg if mode == "angle" else 80.0
        theta = math.radians(-degrees)  # tilt the downward-facing key toward the scene/camera side
        rot_x = np.array([[1.0, 0.0, 0.0], [0.0, math.cos(theta), -math.sin(theta)],
                          [0.0, math.sin(theta), math.cos(theta)]])
        idx, words = quads["key"]
        corner = np.array([float(x) for x in words[2:5]])
        u, v = key_edges
        center = corner + 0.5 * (u + v)
        new_u, new_v = rot_x @ u, rot_x @ v
        new_corner = center - 0.5 * (new_u + new_v)
        values = [*new_corner, *new_u, *new_v]
        comment = lines[idx].partition("#")
        lines[idx] = "quad " + words[1] + " " + " ".join(format(float(x), ".9g") for x in values) + (" #" + comment[2] if comment[1] else "")
    elif mode != "base":
        raise ValueError(f"unknown mode: {mode}")

    final_key = key_rgb if mode == "angle" or mode == "grazing" else key_rgb * (key_factor if mode == "intensity" else 1.0)
    final_fill = fill_rgb
    if mode == "intensity":
        final_fill = fill_rgb + (key_area / fill_area) * (key_rgb - final_key)
    flux_after = key_area * final_key + fill_area * final_fill
    return "\n".join(lines) + "\n", {
        "key_area_scene_units2": key_area, "fill_area_scene_units2": fill_area,
        "proxy_flux_rgb_before": [float(x) for x in flux_before],
        "proxy_flux_rgb_after": [float(x) for x in flux_after],
        "proxy_flux_relative_error_per_channel": [float(x) for x in (flux_after - flux_before) / np.maximum(np.abs(flux_before), 1e-12)],
        "key_emission_rgb_before": [float(x) for x in key_rgb],
        "fill_emission_rgb_before": [float(x) for x in fill_rgb],
        "key_emission_rgb_after": [float(x) for x in final_key],
        "fill_emission_rgb_after": [float(x) for x in final_fill],
    }


def metrics(png_path):
    rgb8 = np.asarray(Image.open(png_path).convert("RGB"), dtype=np.uint8)
    rgb = rgb8.astype(np.float64) / 255.0
    linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    lum = linear @ LUMA
    h, w = lum.shape
    mask = np.zeros((h, w), dtype=bool)
    pts = [(0.24, .84), (.28, .50), (.38, .30), (.56, .20), (.76, .36), (.82, .68), (.72, .86), (.35, .88)]
    from PIL import ImageDraw
    mask_image = Image.new("1", (w, h), 0)
    ImageDraw.Draw(mask_image).polygon([(round(x * (w - 1)), round(y * (h - 1))) for x, y in pts], fill=1)
    mask = np.asarray(mask_image, dtype=bool)
    border = np.zeros_like(mask)
    border[:max(1, int(.12 * h))] = True
    border[:, :max(1, int(.08 * w))] = True
    border[:, int(.92 * w):] = True
    return {
        "mean_luminance": float(lum.mean()),
        "luminance_p05_p50_p95": [float(x) for x in np.percentile(lum, [5, 50, 95])],
        "subject_mask_mean_luminance": float(lum[mask].mean()),
        "background_border_mean_luminance": float(lum[border].mean()),
        "subject_border_luminance_delta": float(abs(lum[mask].mean() - lum[border].mean())),
        "subject_mask_white_clipped_pixel_fraction": float(np.any(rgb8[mask] >= 254, axis=1).mean()),
        "subject_mask_chroma_proxy": float(np.mean(np.max(linear[mask], axis=1) - np.min(linear[mask], axis=1))),
        "proxy_note": "manual subject polygon and border are approximate screen-space proxies, not preference measurements",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer", default=str(ROOT / "build" / "rt_render.exe"))
    parser.add_argument("--tuning-scene", default=str(ROOT / "scenes" / "studio.rt"))
    parser.add_argument("--evaluation-scene", default=str(ROOT / "experiments" / "aesthetic" / "scenes" / "outdoor_eval.rt"))
    parser.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "fixed-flux-lighting-pilot"))
    parser.add_argument("--width", type=int, default=128)
    parser.add_argument("--spp", type=int, default=32)
    parser.add_argument("--seed", type=int, default=20261229)
    parser.add_argument("--depth", type=int, default=6)
    parser.add_argument("--angle-deg", type=float, default=20.0)
    parser.add_argument("--key-factor", type=float, default=1.08)
    args = parser.parse_args()
    renderer = Path(args.renderer).resolve()
    scenes = {"tuning": Path(args.tuning_scene).resolve(), "evaluation": Path(args.evaluation_scene).resolve()}
    output = Path(args.output).resolve()
    if not renderer.is_file() or any(not scene.is_file() for scene in scenes.values()):
        parser.error("renderer and both input scenes must exist")
    if args.width < 24 or args.spp < 1 or args.depth < 1 or not (0 < args.angle_deg < 80) or args.key_factor <= 0:
        parser.error("invalid resolution, samples, depth, angle or key factor")
    if output.exists() and any(output.iterdir()):
        parser.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    dirs = {name: output / name for name in ("scenes", "pfm", "images")}
    for directory in dirs.values():
        directory.mkdir(exist_ok=True)
    report = {"study": "fixed-flux angle and key/fill ratio pilot", "renderer": str(renderer),
              "roles": {name: str(scene) for name, scene in scenes.items()},
              "evaluation_scene_used_for_tuning": False,
              "settings": {"width": args.width, "spp": args.spp, "seed": args.seed, "depth": args.depth,
                           "exposure_ev": 0.0, "display_transform": "reinhard-luminance",
                           "angle_delta_deg": args.angle_deg, "key_factor": args.key_factor},
              "flux_assumption": "scene-unit RGB proxy = sum(area * material emission RGB); a common Lambertian pi factor cancels in relative comparisons; not physical lumens",
              "human_preference": "not measured; no aesthetic claim from image proxies",
              "candidates": {}, "failure_case": {}}
    for role, source_path in scenes.items():
        parsed = reference.read_scene(source_path)
        src_w, src_h = parsed["size"]
        height = max(1, round(args.width * src_h / src_w))
        source = source_path.read_text(encoding="utf-8-sig")
        configs = SCENES[role]
        role_data = {}
        for candidate, mode in (("base", "base"), ("angle_tilt", "angle"), ("key_ratio_up", "intensity"),
                                ("failure_grazing", "grazing")):
            scene_text, flux = scene_edit(source, configs, args.width, height, mode, args.angle_deg, args.key_factor)
            scene_file = dirs["scenes"] / f"{role}-{candidate}.rt"
            pfm_file = dirs["pfm"] / f"{role}-{candidate}.pfm"
            image_file = dirs["images"] / f"{role}-{candidate}.png"
            scene_file.write_text(scene_text, encoding="utf-8")
            start = time.perf_counter()
            proc = subprocess.run([str(renderer), str(scene_file), str(pfm_file), str(args.spp), str(args.seed), str(args.depth)],
                                  text=True, capture_output=True)
            render_seconds = time.perf_counter() - start
            if proc.returncode:
                raise RuntimeError(f"{role}/{candidate} render failed: {proc.stderr.strip() or proc.stdout.strip()}")
            linear = reference.read_pfm(pfm_file)
            start = time.perf_counter()
            Image.fromarray(display(linear, exposure=1.0, tone_map="reinhard-luminance")).save(image_file)
            preview_seconds = time.perf_counter() - start
            role_data[candidate] = {"scene": str(scene_file.relative_to(output)), "pfm": str(pfm_file.relative_to(output)),
                "image": str(image_file.relative_to(output)), "render_wall_seconds": render_seconds,
                "preview_wall_seconds_including_png_write": preview_seconds, "renderer_stdout": proc.stdout.strip(),
                "flux": flux, "proxies": metrics(image_file)}
        report["candidates"][role] = role_data
    report["failure_case"] = {
        "candidate": "failure_grazing", "description": "key emitter is tilted 80 degrees from nadir while area, emission and nominal scene-unit flux stay fixed; grazing direction can send much less useful light to the subject",
        "excluded_from_factor_comparisons": True,
    }
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "scenes": len(scenes), "candidates_per_scene": 4,
                      "resolution": [args.width, round(args.width * 400 / 640)]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
