#!/usr/bin/env python3
"""Save, reload and render small high-key, low-key and backlight presets."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "tools"))
import reference  # noqa: E402
from preview import display  # noqa: E402

SCENES = {"tuning": ROOT / "scenes" / "studio.rt",
          "evaluation": ROOT / "experiments" / "aesthetic" / "scenes" / "metal_eval.rt"}
ROI = {"tuning": (.51, .08, .68, .31), "evaluation": (.39, .18, .62, .57)}


def apply_settings(source, config, width, height, reset=()):
    reset = set(reset)
    lines = source.splitlines()
    camera_values = None
    key_line = fill_line = key_quad = None
    for i, line in enumerate(lines):
        words = line.split("#", 1)[0].split()
        if words and words[0] == "size":
            lines[i] = f"size {width} {height}"
        elif words and words[0] == "camera":
            camera_values = np.array([float(x) for x in words[1:]])
            camera_values[9] += 0.0 if "camera" in reset else float(config.get("camera", {}).get("fov_delta_deg", 0.0))
            lines[i] = "camera " + " ".join(format(float(x), ".9g") for x in camera_values)
        elif words[:2] == ["material", "key"]:
            key_line = (i, words)
        elif words[:2] == ["material", "fill"]:
            fill_line = (i, words)
        elif len(words) == 11 and words[:2] == ["quad", "key"]:
            key_quad = (i, words)
    if camera_values is None or key_line is None or fill_line is None or key_quad is None:
        raise ValueError("scene must contain camera, key/fill light materials and key quad")

    lighting = config["lighting"]
    key_scale = 1.0 if "lighting" in reset else float(lighting["key_scale"])
    fill_scale = 1.0 if "lighting" in reset else float(lighting["fill_scale"])
    tilt = 0.0 if "lighting" in reset else float(lighting["key_tilt_deg"])
    for (idx, words), scale in ((key_line, key_scale), (fill_line, fill_scale)):
        if words[2] != "light":
            raise ValueError("key and fill materials must use light type")
        rgb = [float(x) * scale for x in words[3:6]]
        lines[idx] = " ".join(words[:3] + [format(x, ".9g") for x in rgb])
    idx, words = key_quad
    corner = np.array([float(x) for x in words[2:5]])
    u = np.array([float(x) for x in words[5:8]])
    v = np.array([float(x) for x in words[8:11]])
    center = corner + .5 * (u + v)
    theta = np.radians(-tilt)
    rot = np.array([[1., 0., 0.], [0., np.cos(theta), -np.sin(theta)], [0., np.sin(theta), np.cos(theta)]])
    u2, v2 = rot @ u, rot @ v
    corner2 = center - .5 * (u2 + v2)
    lines[idx] = "quad key " + " ".join(format(float(x), ".9g") for x in np.concatenate((corner2, u2, v2)))
    exposure = 0.0 if "exposure" in reset else float(config["exposure_ev"])
    return "\n".join(lines) + "\n", exposure, {
        "reset_components": sorted(reset), "key_scale": key_scale, "fill_scale": fill_scale,
        "key_tilt_deg": tilt, "exposure_ev": exposure,
        "camera_fov_deg": float(camera_values[9]),
        "key_area": float(np.linalg.norm(np.cross(u2, v2))),
    }


def metrics(code, roi):
    rgb8 = np.asarray(code, dtype=np.uint8)
    srgb = rgb8.astype(np.float64) / 255.0
    linear = np.where(srgb <= .04045, srgb / 12.92, ((srgb + .055) / 1.055) ** 2.4)
    lum = linear @ np.array([.2126, .7152, .0722])
    bright, dark = float(np.percentile(lum, 90)), float(np.percentile(lum, 10))
    return {"mean_display_luminance": float(lum.mean()),
            "luminance_p05_p50_p90_p99": [float(x) for x in np.percentile(lum, [5, 50, 90, 99])],
            "bright_dark_p90_p10_ratio": bright / max(dark, 1e-5),
            "black_fraction_luma_lt_0_02": float((lum < .02).mean()),
            "bright_fraction_luma_gt_0_60": float((lum > .60).mean()),
            "white_clip_fraction": float(np.any(rgb8 >= 254, axis=2).mean()),
            "metal_roi_mean_luminance": float(lum[roi].mean()),
            "metal_roi_dark_fraction_luma_lt_0_02": float((lum[roi] < .02).mean()),
            "metal_roi_white_clip_fraction": float(np.any(rgb8[roi] >= 254, axis=1).mean())}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--renderer", default=str(ROOT / "build" / "rt_render.exe"))
    p.add_argument("--preset-dir", default=str(ROOT / "experiments" / "aesthetic" / "presets"))
    p.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "cinematography-presets-pilot"))
    p.add_argument("--width", type=int, default=128)
    p.add_argument("--spp", type=int, default=32)
    p.add_argument("--seed", type=int, default=20261248)
    p.add_argument("--depth", type=int, default=6)
    args = p.parse_args()
    renderer, preset_dir, output = Path(args.renderer).resolve(), Path(args.preset_dir).resolve(), Path(args.output).resolve()
    if not renderer.is_file() or any(not scene.is_file() for scene in SCENES.values()):
        p.error("renderer and both scenes must exist")
    if args.width < 32 or args.spp < 1 or args.depth < 1:
        p.error("invalid width, spp or depth")
    preset_paths = {name: preset_dir / f"{name}.json" for name in ("high_key", "low_key", "backlight")}
    if any(not path.is_file() for path in preset_paths.values()):
        p.error("high_key.json, low_key.json and backlight.json are required")
    if output.exists() and any(output.iterdir()):
        p.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    dirs = {name: output / name for name in ("settings", "scenes", "pfm", "images")}
    for directory in dirs.values():
        directory.mkdir(exist_ok=True)
    configs = {name: json.loads(path.read_text(encoding="utf-8")) for name, path in preset_paths.items()}
    report = {"study": "editable cinematography preset pilot", "renderer": str(renderer),
              "settings_source": {name: str(path) for name, path in preset_paths.items()},
              "roles": {name: str(path) for name, path in SCENES.items()},
              "evaluation_scene_used_for_tuning": False,
              "global_settings": {"width": args.width, "spp": args.spp, "seed": args.seed,
                                  "depth": args.depth, "display_transform": "reinhard-luminance"},
              "component_reset_modes": ["full", "reset_exposure", "reset_lighting"],
              "human_preference": "not measured; image statistics do not establish whether a film style reads or is preferred",
              "runs": {}, "settings_roundtrip": {}, "render_wall_seconds": {}}
    for role, scene_path in SCENES.items():
        parsed = reference.read_scene(scene_path)
        height = max(1, round(args.width * parsed["size"][1] / parsed["size"][0]))
        text = scene_path.read_text(encoding="utf-8-sig")
        roi_norm = ROI[role]
        roi = np.zeros((height, args.width), dtype=bool)
        roi[round(roi_norm[1]*height):round(roi_norm[3]*height), round(roi_norm[0]*args.width):round(roi_norm[2]*args.width)] = True
        role_runs = {}
        base_config = {"preset": "base", "exposure_ev": 0.0,
                       "lighting": {"key_scale": 1.0, "fill_scale": 1.0, "key_tilt_deg": 0.0},
                       "camera": {"fov_delta_deg": 0.0}}
        variants = [("base", base_config, ())]
        for preset_name, config in configs.items():
            variants.extend([(f"{preset_name}-full", config, ()),
                             (f"{preset_name}-reset_exposure", config, ("exposure",)),
                             (f"{preset_name}-reset_lighting", config, ("lighting",))])
        for label, config, reset in variants:
            saved = {"settings": config, "reset_components": list(reset)}
            settings_path = dirs["settings"] / f"{role}-{label}.json"
            settings_path.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
            loaded = json.loads(settings_path.read_text(encoding="utf-8"))
            scene_text, ev, applied = apply_settings(text, loaded["settings"], args.width, height, loaded["reset_components"])
            replay_text, replay_ev, replay_applied = apply_settings(text, loaded["settings"], args.width, height, loaded["reset_components"])
            scene_hash = hashlib.sha256(scene_text.encode()).hexdigest()
            replay_hash = hashlib.sha256(replay_text.encode()).hexdigest()
            if scene_hash != replay_hash or ev != replay_ev or applied != replay_applied:
                raise RuntimeError(f"settings replay mismatch: {role}/{label}")
            scene_file = dirs["scenes"] / f"{role}-{label}.rt"
            pfm_file = dirs["pfm"] / f"{role}-{label}.pfm"
            png_file = dirs["images"] / f"{role}-{label}.png"
            scene_file.write_text(scene_text, encoding="utf-8")
            start = time.perf_counter()
            proc = subprocess.run([str(renderer), str(scene_file), str(pfm_file), str(args.spp), str(args.seed), str(args.depth)],
                                  text=True, capture_output=True)
            render_seconds = time.perf_counter() - start
            if proc.returncode:
                raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
            start = time.perf_counter()
            hdr = reference.read_pfm(pfm_file)
            finite_mask = np.isfinite(hdr)
            finite_values = hdr[finite_mask]
            code = display(hdr, exposure=2.0 ** ev, tone_map="reinhard-luminance")
            Image.fromarray(code).save(png_file)
            processing_seconds = time.perf_counter() - start
            role_runs[label] = {"settings_file": str(settings_path.relative_to(output)),
                                "settings_hash": hashlib.sha256(settings_path.read_bytes()).hexdigest(),
                                "scene_hash": scene_hash, "replay_hash_equal": scene_hash == replay_hash,
                                "applied_components": applied, "derived_scene": str(scene_file.relative_to(output)),
                                "pfm": str(pfm_file.relative_to(output)), "image": str(png_file.relative_to(output)),
                                "render_wall_seconds": render_seconds,
                                "display_processing_wall_seconds": processing_seconds,
                                "pfm_finite_value_fraction": float(finite_mask.mean()),
                                "pfm_finite_min_max": ([float(finite_values.min()), float(finite_values.max())]
                                                        if finite_values.size else None),
                                "renderer_stdout": proc.stdout.strip(), "metrics": metrics(code, roi)}
            report["render_wall_seconds"][f"{role}-{label}"] = render_seconds
            report["settings_roundtrip"][f"{role}-{label}"] = {"scene_hash_equal": scene_hash == replay_hash,
                                                                    "applied_components_equal": applied == replay_applied}
        report["runs"][role] = {"roi_normalized": list(roi_norm), "results": role_runs}
    # A compact visual index makes the preset and one-component reset effects
    # easy to review without changing the saved per-variant images.
    labels = ["base"] + [f"{name}-{variant}" for name in configs
                         for variant in ("full", "reset_exposure", "reset_lighting")]
    thumb_w, thumb_h, label_h, margin = 192, 120, 24, 8
    sheet = Image.new("RGB", (margin + len(labels) * (thumb_w + margin),
                               margin + len(SCENES) * (thumb_h + label_h + margin)), "#20242a")
    from PIL import ImageDraw
    draw = ImageDraw.Draw(sheet)
    for row, role in enumerate(SCENES):
        y = margin + row * (thumb_h + label_h + margin)
        for col, label in enumerate(labels):
            x = margin + col * (thumb_w + margin)
            item = report["runs"][role]["results"][label]
            image = Image.open(output / item["image"]).convert("RGB")
            image.thumbnail((thumb_w, thumb_h))
            sheet.paste(image, (x, y))
            draw.text((x, y + thumb_h + 3), f"{role}: {label}", fill="white")
    sheet.save(output / "contact-sheet.png")
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "scenes": len(SCENES), "variants_per_scene": 10,
                      "renders": len(report["render_wall_seconds"]), "preset_files": len(configs)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
