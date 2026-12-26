#!/usr/bin/env python3
"""Build blinded exposure-only pairs on tuning and held-out evaluation scenes."""
import argparse
import html
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import time

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import reference  # noqa: E402


def proxy(image_path):
    rgb8 = np.asarray(Image.open(image_path).convert("RGB"), dtype=np.uint8)
    rgb = rgb8.astype(np.float64) / 255.0
    linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    lum = linear @ np.array([.2126, .7152, .0722])
    h, w = lum.shape
    roi = lum[int(.22 * h):int(.91 * h), int(.14 * w):int(.86 * w)]
    border_mask = np.zeros((h, w), dtype=bool)
    border_mask[:max(1, int(.12 * h)), :] = True
    border_mask[:, :max(1, int(.08 * w))] = True
    border_mask[:, int(.92 * w):] = True
    border = lum[border_mask]
    roi_rgb = linear[int(.22 * h):int(.91 * h), int(.14 * w):int(.86 * w)]
    return {
        "mean_luminance": float(lum.mean()),
        "luminance_p05_p50_p95": [float(v) for v in np.percentile(lum, [5, 50, 95])],
        "mean_rgb_linear": [float(v) for v in linear.mean(axis=(0, 1))],
        "mean_chroma_proxy": float(np.mean(np.max(linear, axis=2) - np.min(linear, axis=2))),
        "fixed_roi_border_luminance_delta": float(abs(roi.mean() - border.mean())),
        "fixed_roi_border_rgb_distance": float(np.linalg.norm(roi_rgb.mean(axis=(0, 1)) - linear[border_mask].mean(axis=0))),
        "clipped_pixel_fraction": float(np.mean(np.any(rgb8 >= 254, axis=2))),
        "proxy_note": "fixed image regions and channel summaries are non-semantic proxies, not preference measurements",
    }


def preview(pfm, path, ev):
    subprocess.run([sys.executable, str(ROOT / "tools" / "preview.py"), str(pfm),
                    "--output", str(path), "--tone-map", "reinhard-luminance",
                    "--exposure-ev", str(ev)], check=True, stdout=subprocess.DEVNULL)


def make_ballot(path, pairs, width, height):
    sections = []
    for item in pairs:
        sections.append(f"""<section class="pair" data-id="{html.escape(item['id'])}">
<h2>{html.escape(item['role'])}: {html.escape(item['id'])}</h2>
<div class="images"><figure><img src="pairs/{html.escape(item['left_file'])}"><figcaption>Left</figcaption></figure>
<figure><img src="pairs/{html.escape(item['right_file'])}"><figcaption>Right</figcaption></figure></div>
<fieldset><legend>Which exposure rendering do you prefer?</legend>
<label><input type="radio" name="{html.escape(item['id'])}" value="left"> Left</label>
<label><input type="radio" name="{html.escape(item['id'])}" value="tie"> Tie</label>
<label><input type="radio" name="{html.escape(item['id'])}" value="right"> Right</label></fieldset></section>""")
    doc = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Exposure transfer ballot</title><style>body{{font:16px system-ui;max-width:1100px;margin:auto;padding:1rem;background:#1d2025;color:#eee}}
.pair{{padding:1rem;margin:2rem 0;background:#292d34}}.images{{display:grid;grid-template-columns:1fr 1fr;gap:1rem}}figure{{margin:0;text-align:center}}
img{{width:100%;height:auto}}fieldset{{display:flex;gap:2rem;margin-top:1rem}}</style>
<h1>Exposure transfer check</h1><p>{width} × {height}. Choose left, tie, or right; nothing is selected by default.</p>
{''.join(sections)}<button id="save">Download ballot JSON</button><output></output>
<script>document.getElementById('save').onclick=()=>{{const pairs=[...document.querySelectorAll('.pair')].map(p=>{{const v=p.querySelector('input:checked');return {{pair_id:p.dataset.id,choice:v?v.value:null}};}});
const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify({{pairs}},null,2)],{{type:'application/json'}}));a.download='ballot.json';a.click();document.querySelector('output').textContent='Ballot downloaded';}};</script></html>"""
    path.write_text(doc, encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--renderer", default=str(ROOT / "build" / "rt_render.exe"))
    p.add_argument("--tuning-scene", default=str(ROOT / "scenes" / "studio.rt"))
    p.add_argument("--evaluation-scene", default=str(ROOT / "experiments" / "aesthetic" / "scenes" / "outdoor_eval.rt"))
    p.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "exposure-transfer-pilot"))
    p.add_argument("--width", type=int, default=160)
    p.add_argument("--spp", type=int, default=32)
    p.add_argument("--seed", type=int, default=20261227)
    p.add_argument("--randomization-seed", type=int, default=407)
    p.add_argument("--depth", type=int, default=6)
    p.add_argument("--alternate-ev", type=float, default=0.7)
    args = p.parse_args()
    renderer = Path(args.renderer).resolve()
    scene_paths = {"tuning": Path(args.tuning_scene).resolve(), "evaluation": Path(args.evaluation_scene).resolve()}
    output = Path(args.output).resolve()
    if not renderer.is_file() or any(not s.is_file() for s in scene_paths.values()):
        p.error("renderer and both scene files must exist")
    if args.width < 24 or args.spp < 1 or args.depth < 1 or not math.isfinite(args.alternate_ev):
        p.error("width >= 24, positive spp/depth and finite alternate EV required")
    if output.exists() and any(output.iterdir()):
        p.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    dirs = {n: output / n for n in ("pfm", "candidates", "pairs", "scenes", "diagnostics")}
    for d in dirs.values():
        d.mkdir(exist_ok=True)

    entries, metrics, timing = [], {}, {}
    source_size = {}
    for role, scene_path in scene_paths.items():
        parsed = reference.read_scene(scene_path)
        src_w, src_h = parsed["size"]
        height = max(1, int(math.floor(args.width * src_h / src_w + .5)))
        source_size[role] = [src_w, src_h]
        original = scene_path.read_text(encoding="utf-8-sig")
        rewritten, count = [], 0
        for line in original.splitlines():
            before, marker, comment = line.partition("#")
            words = before.split()
            if words and words[0] == "size":
                rewritten.append(f"size {args.width} {height}" + (f" #{comment}" if marker else ""))
                count += 1
            else:
                rewritten.append(line)
        if count != 1:
            p.error(f"{scene_path}: expected exactly one size line")
        scene_file = dirs["scenes"] / f"{role}.rt"
        scene_file.write_text("\n".join(rewritten) + "\n", encoding="utf-8")
        pfm_file = dirs["pfm"] / f"{role}.pfm"
        started = time.perf_counter()
        proc = subprocess.run([str(renderer), str(scene_file), str(pfm_file), str(args.spp), str(args.seed), str(args.depth)],
                              capture_output=True, text=True)
        elapsed = time.perf_counter() - started
        if proc.returncode:
            raise RuntimeError(f"{role} render failed: {proc.stderr.strip() or proc.stdout.strip()}")
        timing[role] = {"wall_seconds": elapsed, "renderer_stdout": proc.stdout.strip()}
        base_png = dirs["candidates"] / f"{role}-ev0.png"
        alt_png = dirs["candidates"] / f"{role}-ev{args.alternate_ev:+.2f}.png"
        fail_png = dirs["diagnostics"] / f"{role}-overexposure-ev+2.png"
        preview(pfm_file, base_png, 0.0)
        preview(pfm_file, alt_png, args.alternate_ev)
        preview(pfm_file, fail_png, 2.0)
        metrics[role] = {"ev_0": proxy(base_png), f"ev_{args.alternate_ev:+.2f}": proxy(alt_png),
                         "failure_ev_+2.00": proxy(fail_png)}
        pair_id = "p01" if role == "tuning" else "p02"
        entries.append({"id": pair_id, "role": role, "base": base_png, "alternate": alt_png,
                        "height": height, "description": f"same linear PFM, display exposure 0 vs {args.alternate_ev:+.2f} EV"})

    rng = random.Random(args.randomization_seed)
    ballot_items, answer_key = [], []
    for e in entries:
        if rng.randrange(2):
            left, right, left_name, right_name = e["alternate"], e["base"], f"ev_{args.alternate_ev:+.2f}", "ev_0"
        else:
            left, right, left_name, right_name = e["base"], e["alternate"], "ev_0", f"ev_{args.alternate_ev:+.2f}"
        left_file, right_file = f"{e['id']}-left.png", f"{e['id']}-right.png"
        (dirs["pairs"] / left_file).write_bytes(left.read_bytes())
        (dirs["pairs"] / right_file).write_bytes(right.read_bytes())
        ballot_items.append({"id": e["id"], "role": e["role"], "left_file": left_file, "right_file": right_file})
        answer_key.append({"id": e["id"], "role": e["role"], "description": e["description"],
                           "left_candidate": left_name, "right_candidate": right_name})
    make_ballot(output / "comparison.html", ballot_items, args.width, entries[0]["height"])
    (output / "answer-key.json").write_text(json.dumps({"randomization_seed": args.randomization_seed,
        "renderer_seed": args.seed, "pairs": answer_key}, indent=2) + "\n", encoding="utf-8")
    report = {
        "study": "exposure transfer pilot",
        "roles": {"tuning": str(scene_paths["tuning"]), "evaluation": str(scene_paths["evaluation"])},
        "evaluation_scene_used_for_tuning": False,
        "renderer": str(renderer), "settings": {"width": args.width, "aspect_preserved": True,
            "source_sizes": source_size, "spp": args.spp, "seed": args.seed, "depth": args.depth,
            "display_transform": "reinhard-luminance", "base_ev": 0.0, "alternate_ev": args.alternate_ev,
            "randomization_seed": args.randomization_seed},
        "render_wall_seconds": timing, "proxy_metrics": metrics,
        "failure_case": {"description": "diagnostic only: +2 EV causes highlight compression/clipping after tone mapping; excluded from ballot",
            "files": [str((dirs["diagnostics"] / "tuning-overexposure-ev+2.png").relative_to(output)),
                      str((dirs["diagnostics"] / "evaluation-overexposure-ev+2.png").relative_to(output))]},
        "human_preference": "not measured; metrics do not establish preference or aesthetic quality",
        "reproduction": ["python experiments/aesthetic/run_exposure_transfer.py", f"--renderer {renderer}",
                         f"--width {args.width} --spp {args.spp} --seed {args.seed}",
                         f"--randomization-seed {args.randomization_seed} --depth {args.depth}",
                         f"--alternate-ev {args.alternate_ev}", f"--output {output}"],
    }
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "pairs": len(entries), "width": args.width,
                      "height": entries[0]["height"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
