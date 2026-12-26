#!/usr/bin/env python3
"""Render an opt-in, blinded pairwise aesthetic probe from scenes/studio.rt."""
import argparse
import html
import json
import math
from pathlib import Path
import random
import shutil
import subprocess
import sys
import time

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import reference  # noqa: E402


def variant_text(source, width, height, *, key_factor=None, camera_x=None, light_name="key"):
    result = []
    saw_size = saw_camera = saw_light = False
    for line in source.splitlines():
        content, marker, comment = line.partition("#")
        words = content.split()
        if words and words[0] == "size":
            result.append(f"size {width} {height}" + (f" #{comment}" if marker else ""))
            saw_size = True
        elif words and words[0] == "camera" and camera_x is not None:
            if len(words) != 11:
                raise ValueError("camera line must have 10 numeric values")
            values = list(map(float, words[1:]))
            values[0] = camera_x
            result.append("camera " + " ".join(format(x, ".9g") for x in values) +
                          (f" #{comment}" if marker else ""))
            saw_camera = True
        elif words and words[0] == "material" and len(words) >= 6 and words[1] == light_name and key_factor is not None:
            if words[2] != "light":
                raise ValueError(f"{light_name} is not a light material")
            values = [float(x) * key_factor for x in words[3:6]]
            result.append("material " + " ".join(words[1:3]) + " " +
                          " ".join(format(x, ".9g") for x in values) +
                          (f" #{comment}" if marker else ""))
            saw_light = True
        else:
            result.append(line)
    if not saw_size or (camera_x is not None and not saw_camera) or (key_factor is not None and not saw_light):
        raise ValueError("source scene is missing the requested size, camera or light material")
    return "\n".join(result) + "\n"


def render(exe, scene_path, pfm_path, spp, seed, depth):
    start = time.perf_counter()
    p = subprocess.run([str(exe), str(scene_path), str(pfm_path), str(spp), str(seed), str(depth)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    elapsed = time.perf_counter() - start
    if p.returncode:
        detail = p.stderr.strip() or p.stdout.strip() or f"exit {p.returncode}"
        raise RuntimeError(f"renderer failed for {scene_path.name}: {detail}")
    return elapsed, p.stdout.strip()


def display_png(pfm_path, png_path, exposure_ev):
    preview = ROOT / "tools" / "preview.py"
    subprocess.run([sys.executable, str(preview), str(pfm_path), "--output", str(png_path),
                    "--tone-map", "reinhard-luminance", "--exposure-ev", str(exposure_ev)],
                   check=True, stdout=subprocess.DEVNULL)


def proxies(path):
    rgb = np.asarray(Image.open(path).convert("RGB"), dtype=np.float64) / 255.0
    linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    lum = linear @ np.array([.2126, .7152, .0722])
    h, w = lum.shape
    subject = lum[int(.24*h):int(.93*h), int(.16*w):int(.84*w)]
    border_mask = np.zeros((h, w), dtype=bool)
    border_mask[:max(1, int(.12*h)), :] = True
    border_mask[:, :max(1, int(.08*w))] = True
    border_mask[:, int(.92*w):] = True
    border = lum[border_mask]
    center_rgb = linear[int(.24*h):int(.93*h), int(.16*w):int(.84*w)].mean(axis=(0, 1))
    border_rgb = linear[border_mask].mean(axis=0)
    return {
        "display_mean_luminance": float(lum.mean()),
        "display_luminance_p05_p50_p95": [float(x) for x in np.percentile(lum, [5, 50, 95])],
        "display_mean_rgb_linear": [float(x) for x in linear.mean(axis=(0, 1))],
        "display_mean_chroma_proxy": float(np.mean(np.max(linear, axis=2) - np.min(linear, axis=2))),
        "fixed_roi_luminance": float(subject.mean()),
        "border_luminance": float(border.mean()),
        "fixed_roi_border_luminance_delta": float(abs(subject.mean() - border.mean())),
        "fixed_roi_border_rgb_distance": float(np.linalg.norm(center_rgb - border_rgb)),
        "proxy_note": "fixed image regions are crude proxies, not semantic subject masks or human preference",
    }


def write_ballot(path, pairs, width, height):
    cards = []
    for pair in pairs:
        cards.append(f"""<section class="pair" data-pair="{html.escape(pair['id'])}">
<h2>Pair {html.escape(pair['id'])}</h2>
<div class="images"><figure><img src="pairs/{html.escape(pair['left_file'])}" alt="Left candidate"><figcaption>Left</figcaption></figure>
<figure><img src="pairs/{html.escape(pair['right_file'])}" alt="Right candidate"><figcaption>Right</figcaption></figure></div>
<fieldset><legend>Which image do you prefer?</legend>
<label><input type="radio" name="{html.escape(pair['id'])}" value="left"> Left</label>
<label><input type="radio" name="{html.escape(pair['id'])}" value="tie"> Tie</label>
<label><input type="radio" name="{html.escape(pair['id'])}" value="right"> Right</label></fieldset></section>""")
    doc = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Studio image pair ballot</title><style>
body{{font:16px system-ui,sans-serif;max-width:1100px;margin:auto;padding:1rem;background:#1d2025;color:#eee}}
.pair{{margin:2rem 0;padding:1rem;background:#292d34;border-radius:10px}}.images{{display:grid;grid-template-columns:1fr 1fr;gap:1rem}}
figure{{margin:0;text-align:center}}img{{width:100%;height:auto;image-rendering:auto}}figcaption{{padding:.35rem}}
fieldset{{display:flex;gap:2rem;margin-top:1rem}}button{{padding:.7rem 1rem;margin:1rem 0;font-size:1rem}}
</style><h1>Studio image preference</h1><p>Resolution: {width} × {height}. Choose left, right, or tie for each pair. No choice is preselected.</p>
{''.join(cards)}<button id="save">Download ballot JSON</button><output id="status"></output>
<script>document.getElementById('save').onclick=()=>{{const pairs=[...document.querySelectorAll('.pair')].map(p=>{{const v=p.querySelector('input:checked');return {{pair_id:p.dataset.pair,choice:v?v.value:null}};}});
const data={{created_at:new Date().toISOString(),pairs}};const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{{type:'application/json'}}));a.download='ballot.json';a.click();URL.revokeObjectURL(a.href);document.querySelector('output').textContent='Ballot downloaded.';}};</script></html>"""
    path.write_text(doc, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer", default=str(ROOT / "build" / "rt_render.exe"))
    parser.add_argument("--scene", default=str(ROOT / "scenes" / "studio.rt"))
    parser.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "studio-pilot"))
    parser.add_argument("--width", type=int, default=128)
    parser.add_argument("--spp", type=int, default=16)
    parser.add_argument("--reference-spp", type=int, default=64)
    parser.add_argument("--seed", type=int, default=20261226)
    parser.add_argument("--randomization-seed", type=int, default=403)
    parser.add_argument("--depth", type=int, default=6)
    parser.add_argument("--light-material", default="key")
    args = parser.parse_args()
    renderer, scene_path, output = Path(args.renderer).resolve(), Path(args.scene).resolve(), Path(args.output).resolve()
    if not renderer.is_file() or not scene_path.is_file():
        parser.error("renderer and source scene must exist")
    if args.width < 24 or args.spp < 1 or args.reference_spp < args.spp or args.depth < 1:
        parser.error("width must be >=24, spp/depth positive, and reference-spp >= spp")
    if output.exists() and any(output.iterdir()):
        parser.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    scenes_dir, pfm_dir, display_dir, pairs_dir = (output / d for d in ("scenes", "pfm", "candidates", "pairs"))
    for d in (scenes_dir, pfm_dir, display_dir, pairs_dir):
        d.mkdir(exist_ok=True)
    source_text = scene_path.read_text(encoding="utf-8-sig")
    source = reference.read_scene(scene_path)
    source_width, source_height = source["size"]
    height = max(1, int(math.floor(args.width * source_height / source_width + .5)))

    variant_specs = {
        "base": {"key_factor": None, "camera_x": None, "spp": args.spp},
        "key_070": {"key_factor": .70, "camera_x": None, "spp": args.spp},
        "camera_x_300": {"key_factor": None, "camera_x": 3.0, "spp": args.spp},
        "base_reference": {"key_factor": None, "camera_x": None, "spp": args.reference_spp},
    }
    timings = {}
    for name, spec in variant_specs.items():
        text = variant_text(source_text, args.width, height,
                            key_factor=spec["key_factor"], camera_x=spec["camera_x"],
                            light_name=args.light_material)
        scene_file = scenes_dir / f"{name}.rt"
        pfm_file = pfm_dir / f"{name}.pfm"
        scene_file.write_text(text, encoding="utf-8")
        elapsed, stdout = render(renderer, scene_file, pfm_file, spec["spp"], args.seed, args.depth)
        timings[name] = {"wall_seconds": elapsed, "spp": spec["spp"], "renderer_stdout": stdout}

    base_low = reference.read_pfm(pfm_dir / "base.pfm")
    base_high = reference.read_pfm(pfm_dir / "base_reference.pfm")
    physical_reference = reference.metrics(base_low, base_high)
    physical_reference["interpretation"] = "low/high-spp linear-image difference is a sampling-noise proxy, not an aesthetic score"

    candidates = {
        "base_display": (pfm_dir / "base.pfm", 0.0),
        "key_070": (pfm_dir / "key_070.pfm", 0.0),
        "camera_x_300": (pfm_dir / "camera_x_300.pfm", 0.0),
        "exposure_plus_070": (pfm_dir / "base.pfm", .7),
    }
    proxy_data = {}
    for name, (pfm, ev) in candidates.items():
        image = display_dir / f"{name}.png"
        display_png(pfm, image, ev)
        proxy_data[name] = proxies(image)

    specs = [
        {"id": "p01", "factor": "lighting", "a": "base_display", "b": "key_070",
         "description": "key light intensity only; 0.70×, same spectrum and geometry"},
        {"id": "p02", "factor": "composition", "a": "base_display", "b": "camera_x_300",
         "description": "camera eye x only; target, up vector, FOV, lighting and scene are fixed"},
        {"id": "p03", "factor": "exposure", "a": "base_display", "b": "exposure_plus_070",
         "description": "display exposure only; same linear PFM, Reinhard luminance, +0.7 EV"},
    ]
    rng = random.Random(args.randomization_seed)
    pairs, key = [], []
    for spec in specs:
        left_candidate, right_candidate = (spec["a"], spec["b"]) if rng.randrange(2) == 0 else (spec["b"], spec["a"])
        left_file, right_file = f"{spec['id']}-left.png", f"{spec['id']}-right.png"
        shutil.copyfile(display_dir / f"{left_candidate}.png", pairs_dir / left_file)
        shutil.copyfile(display_dir / f"{right_candidate}.png", pairs_dir / right_file)
        pairs.append({"id": spec["id"], "left_file": left_file, "right_file": right_file})
        key.append({"id": spec["id"], "factor": spec["factor"], "description": spec["description"],
                    "left_candidate": left_candidate, "right_candidate": right_candidate,
                    "left_proxy": proxy_data[left_candidate], "right_proxy": proxy_data[right_candidate]})
    write_ballot(output / "comparison.html", pairs, args.width, height)
    key_data = {"randomization_seed": args.randomization_seed, "renderer_seed": args.seed, "pairs": key}
    (output / "answer-key.json").write_text(json.dumps(key_data, indent=2) + "\n", encoding="utf-8")
    report = {
        "study": "aesthetic studio pilot",
        "scene": str(scene_path),
        "renderer": str(renderer),
        "resolution": {"width": args.width, "height": height, "aspect_preserved": True},
        "settings": {"spp": args.spp, "reference_spp": args.reference_spp,
                     "seed": args.seed, "depth": args.depth,
                     "display": "reinhard-luminance", "exposure_ev_base": 0.0,
                     "exposure_ev_alt": .7},
        "randomization_seed": args.randomization_seed,
        "render_wall_seconds": timings,
        "baseline_low_vs_high_spp": physical_reference,
        "candidate_proxies": proxy_data,
        "human_preference": "not measured; the ballot is provided for a future human evaluation",
        "proxy_limitations": "mean luminance, channel/chroma summaries and fixed center-vs-border contrast are not semantic aesthetic judgments",
    }
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "resolution": report["resolution"],
                      "renders": len(timings), "pairs": len(pairs)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
