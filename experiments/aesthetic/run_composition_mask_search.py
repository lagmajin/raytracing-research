#!/usr/bin/env python3
"""Generate a small orbit/dolly camera set and inspect subject-mask cropping."""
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

SUBJECT_MATERIALS = {
    "tuning": {"plinth", "teal", "gold", "coral", "porcelain"},
    "evaluation": {"stone", "ochre", "blue", "pale"},
}
LUMA = np.array([0.2126, 0.7152, 0.0722])


def parse_scene(text):
    lines = text.splitlines()
    camera = None
    for i, line in enumerate(lines):
        words = line.split("#", 1)[0].split()
        if words and words[0] == "camera":
            if camera is not None or len(words) != 11:
                raise ValueError("expected one camera line with ten values")
            camera = (i, np.array([float(x) for x in words[1:]]))
    if camera is None:
        raise ValueError("scene has no camera")
    return lines, camera


def candidates(camera_values, angle_deg):
    eye, target = camera_values[:3], camera_values[3:6]
    offset = eye - target
    theta = math.radians(angle_deg)
    rot = np.array([[math.cos(theta), 0, math.sin(theta)], [0, 1, 0], [-math.sin(theta), 0, math.cos(theta)]])
    return {
        "base": camera_values.copy(),
        "orbit_left": np.concatenate((target + rot @ offset, camera_values[3:])),
        "orbit_right": np.concatenate((target + rot.T @ offset, camera_values[3:])),
        "dolly_out": np.concatenate((target + 1.12 * offset, camera_values[3:])),
        "failure_dolly_in": np.concatenate((target + 0.52 * offset, camera_values[3:])),
    }


def replace_camera_and_size(lines, camera_info, values, width, height):
    out = []
    for line in lines:
        before, marker, comment = line.partition("#")
        words = before.split()
        if words and words[0] == "camera":
            out.append("camera " + " ".join(format(float(x), ".9g") for x in values) + (" #" + comment if marker else ""))
        elif words and words[0] == "size":
            out.append(f"size {width} {height}" + (" #" + comment if marker else ""))
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def mask_scene(scene_text, role, values, width, height, fov):
    lines, camera = parse_scene(scene_text)
    camera_values = values.copy()
    camera_values[9] = fov
    text = replace_camera_and_size(lines, camera, camera_values, width, height)
    mask_lines = []
    for line in text.splitlines():
        before, marker, comment = line.partition("#")
        words = before.split()
        if words and words[0] == "material":
            if len(words) >= 3 and words[2] == "light":
                mask_lines.append(line)
            elif words[1] in SUBJECT_MATERIALS[role]:
                mask_lines.append(f"material {words[1]} diffuse 1 1 1")
            else:
                mask_lines.append(f"material {words[1]} diffuse 0 0 0")
        else:
            mask_lines.append(line)
    return "\n".join(mask_lines) + "\n"


def render(exe, scene_path, pfm_path, spp, seed, depth):
    start = time.perf_counter()
    p = subprocess.run([str(exe), str(scene_path), str(pfm_path), str(spp), str(seed), str(depth)],
                       text=True, capture_output=True)
    seconds = time.perf_counter() - start
    if p.returncode:
        raise RuntimeError(p.stderr.strip() or p.stdout.strip() or f"render failed: {scene_path}")
    return seconds, p.stdout.strip()


def binary_mask(pfm_path, threshold=0.02):
    rgb = reference.read_pfm(pfm_path).astype(np.float64)
    return (rgb @ LUMA) > threshold


def mask_metrics(narrow, wide, fov, wide_fov):
    h, w = narrow.shape
    wh, ww = wide.shape
    base_area = int(narrow.sum())
    wide_area = int(wide.sum())
    # Same camera orientation, wider FOV: crop the central angular window corresponding to the native view.
    linear_ratio = math.tan(math.radians(fov / 2)) / math.tan(math.radians(wide_fov / 2))
    crop_w = max(1, min(ww, round(ww * linear_ratio)))
    crop_h = max(1, min(wh, round(wh * linear_ratio)))
    x0, y0 = (ww - crop_w) // 2, (wh - crop_h) // 2
    native_window_in_wide = wide[y0:y0 + crop_h, x0:x0 + crop_w]
    visible_fraction = float(native_window_in_wide.sum() / max(wide_area, 1))
    wide_edge = bool(wide[:2].any() or wide[-2:].any() or wide[:, :2].any() or wide[:, -2:].any())
    edge_band = max(2, round(min(h, w) * .01))
    crop = bool(narrow[:edge_band].any() or narrow[-edge_band:].any() or
                narrow[:, :edge_band].any() or narrow[:, -edge_band:].any())
    ys, xs = np.where(narrow)
    bbox = None if len(xs) == 0 else [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
    return {"mask_pixels_in_frame": base_area, "wide_fov_mask_pixels": wide_area,
            "estimated_visible_fraction": visible_fraction, "touches_frame_edge": crop,
            "wide_reference_mask_touches_frame_edge": wide_edge,
            "mask_bbox_px": bbox, "mask_bbox_normalized": None if bbox is None else
                [bbox[0] / w, bbox[1] / h, bbox[2] / w, bbox[3] / h],
            "visibility_method": "fraction of the wide-FOV mask's pixels inside the central angular window of native FOV; approximate screen-space coverage, includes occlusion from black geometry"}


def image_metrics(png):
    rgb8 = np.asarray(Image.open(png).convert("RGB"), dtype=np.uint8)
    rgb = rgb8.astype(np.float64) / 255.0
    linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    lum = linear @ LUMA
    h, w = lum.shape
    mask = np.zeros((h, w), dtype=bool)
    polygon = [(0.24, .84), (.28, .50), (.38, .30), (.56, .20), (.76, .36), (.82, .68), (.72, .86), (.35, .88)]
    from PIL import ImageDraw
    im = Image.new("1", (w, h), 0)
    ImageDraw.Draw(im).polygon([(round(x * (w - 1)), round(y * (h - 1))) for x, y in polygon], fill=1)
    mask = np.asarray(im, dtype=bool)
    return {"mean_luminance": float(lum.mean()),
            "luminance_p05_p50_p95": [float(x) for x in np.percentile(lum, [5, 50, 95])],
            "fixed_roi_mean_luminance": float(lum[mask].mean()),
            "fixed_roi_luminance_range_p10_p90": [float(x) for x in np.percentile(lum[mask], [10, 90])],
            "proxy_note": "fixed screen-space ROI, not the generated mask and not a preference measure"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--renderer", default=str(ROOT / "build" / "rt_render.exe"))
    p.add_argument("--tuning-scene", default=str(ROOT / "scenes" / "studio.rt"))
    p.add_argument("--evaluation-scene", default=str(ROOT / "experiments" / "aesthetic" / "scenes" / "outdoor_eval.rt"))
    p.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "composition-mask-pilot-v6"))
    p.add_argument("--width", type=int, default=128)
    p.add_argument("--spp", type=int, default=24)
    p.add_argument("--seed", type=int, default=20261230)
    p.add_argument("--depth", type=int, default=6)
    p.add_argument("--orbit-deg", type=float, default=12.0)
    args = p.parse_args()
    renderer = Path(args.renderer).resolve()
    scenes = {"tuning": Path(args.tuning_scene).resolve(), "evaluation": Path(args.evaluation_scene).resolve()}
    output = Path(args.output).resolve()
    if not renderer.is_file() or any(not q.is_file() for q in scenes.values()):
        p.error("renderer and both scenes must exist")
    if args.width < 24 or args.spp < 1 or args.depth < 1 or not (0 < args.orbit_deg < 35):
        p.error("invalid width, spp, depth or orbit angle")
    if output.exists() and any(output.iterdir()):
        p.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    dirs = {n: output / n for n in ("scenes", "pfm", "images", "masks")}
    for d in dirs.values():
        d.mkdir(exist_ok=True)
    report = {"study": "limited composition mask search", "renderer": str(renderer),
              "roles": {n: str(v) for n, v in scenes.items()}, "evaluation_scene_used_for_tuning": False,
              "settings": {"width": args.width, "spp": args.spp, "seed": args.seed, "depth": args.depth,
                           "exposure_ev": 0.0, "display_transform": "reinhard-luminance",
                           "orbit_delta_deg": args.orbit_deg, "mask_width": max(512, args.width * 4),
                           "mask_spp": 4, "wide_reference_fov_deg": 120.0,
                           "minimum_visible_fraction": 0.70, "edge_touch_rejected": True},
              "human_preference": "not measured; visibility and image proxies do not establish preference",
              "candidates": {}, "failure_case": {"by_scene": {}}}
    for role, scene_path in scenes.items():
        parsed = reference.read_scene(scene_path)
        src_w, src_h = parsed["size"]
        height = max(1, round(args.width * src_h / src_w))
        mask_width = max(512, args.width * 4)
        mask_height = max(1, round(mask_width * src_h / src_w))
        source = scene_path.read_text(encoding="utf-8-sig")
        lines, (_, base_camera) = parse_scene(source)
        variants = candidates(base_camera, args.orbit_deg)
        role_data = {}
        for name, cam in variants.items():
            scene_text = replace_camera_and_size(lines, None, cam, args.width, height)
            scene_out = dirs["scenes"] / f"{role}-{name}.rt"
            pfm_out = dirs["pfm"] / f"{role}-{name}.pfm"
            png_out = dirs["images"] / f"{role}-{name}.png"
            scene_out.write_text(scene_text, encoding="utf-8")
            render_seconds, stdout = render(renderer, scene_out, pfm_out, args.spp, args.seed, args.depth)
            start = time.perf_counter()
            Image.fromarray(display(reference.read_pfm(pfm_out), exposure=1.0, tone_map="reinhard-luminance")).save(png_out)
            preview_seconds = time.perf_counter() - start
            narrow_path = dirs["masks"] / f"{role}-{name}-native.pfm"
            wide_path = dirs["masks"] / f"{role}-{name}-wide.pfm"
            narrow_scene = dirs["scenes"] / f"{role}-{name}-mask-native.rt"
            wide_scene = dirs["scenes"] / f"{role}-{name}-mask-wide.rt"
            narrow_scene.write_text(mask_scene(source, role, cam, mask_width, mask_height, base_camera[9]), encoding="utf-8")
            wide_scene.write_text(mask_scene(source, role, cam, mask_width, mask_height, 120.0), encoding="utf-8")
            mask_time = 0.0
            for mask_scene_path, mask_pfm in ((narrow_scene, narrow_path), (wide_scene, wide_path)):
                seconds, _ = render(renderer, mask_scene_path, mask_pfm, 4, args.seed, args.depth)
                mask_time += seconds
            native, wide = binary_mask(narrow_path), binary_mask(wide_path)
            Image.fromarray((native * 255).astype(np.uint8), mode="L").save(dirs["masks"] / f"{role}-{name}-native.png")
            Image.fromarray((wide * 255).astype(np.uint8), mode="L").save(dirs["masks"] / f"{role}-{name}-wide.png")
            mask_data = mask_metrics(native, wide, base_camera[9], 120.0)
            mask_data["accepted"] = bool(not mask_data["touches_frame_edge"] and
                                           mask_data["estimated_visible_fraction"] >= 0.70)
            candidate_data = {"camera": [float(x) for x in cam], "beauty_scene": str(scene_out.relative_to(output)),
                               "pfm": str(pfm_out.relative_to(output)), "image": str(png_out.relative_to(output)),
                               "render_wall_seconds": render_seconds, "preview_wall_seconds": preview_seconds,
                               "two_mask_render_wall_seconds": mask_time, "renderer_stdout": stdout,
                               "mask": mask_data, "image_proxies": image_metrics(png_out)}
            if name == "failure_dolly_in":
                report["failure_case"]["by_scene"][role] = candidate_data
            else:
                role_data[name] = candidate_data
        report["candidates"][role] = role_data
    report["failure_case"].update({"candidate": "failure_dolly_in",
        "description": "52% camera distance can make the subject silhouette touch/cross the frame and reduce estimated visibility; diagnostic only, not a preferred candidate"})
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "scenes": len(scenes), "candidates_per_scene": 4,
                      "failure_diagnostic_per_scene": 1, "width": args.width}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
