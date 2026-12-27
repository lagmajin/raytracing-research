"""Evaluate a single fixed Bedroom emitter in relative linear RGB/XYZ.

This experiment holds paths, material parameters and spectrum fixed. Keep
the same random numbers across two endpoints and the optional control.
"""
import argparse
import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image

from bedroom_photometry import XYZ, display, read_pfm, save_pfm


def variant(scene, emitter, scale):
    lines = []
    found = 0
    for line in scene.read_text().splitlines():
        t = line.split()
        if t[:3] == ["material", emitter, "light"]:
            found += 1
            line = " ".join(t[:3]+[str(scale*float(c)) for c in t[3:6]]+t[6:])
        elif t and t[0] in ("obj", "albedo-map"):
            t[2] = (scene.parent/t[2]).resolve().as_posix()
            line = " ".join(t)
        lines.append(line)
    if found != 1:
        raise ValueError("expected exactly one named Bedroom emitter")
    return "\n".join(lines)+"\n"


def measure(image, roi):
    x, y, w, h = roi
    if min(x, y) < 0 or min(w, h) <= 0 or x+w > image.shape[1] or y+h > image.shape[0]:
        raise ValueError("ROI is outside the image")
    return float((image[y:y+h, x:x+w] @ XYZ[1]).mean())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("renderer", type=Path)
    p.add_argument("scene", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--emitter", default="lamp70")
    p.add_argument("--light", type=int, nargs=4, default=[1550, 1008, 80, 14])
    p.add_argument("--shade", type=int, nargs=4, default=[1550, 967, 80, 14])
    p.add_argument("--verify", action="store_true", help="retrace the half-intensity case")
    p.add_argument("--spp", type=int, default=32)
    p.add_argument("--passes", type=int, default=12)
    args = p.parse_args()
    if not 2 <= args.passes <= 4096 or args.spp <= 0 or args.spp % 2:
        p.error("expected 2..4096 passes and positive even spp")
    folder = args.output.resolve()
    folder.mkdir(parents=True)
    options = [str(args.spp), "42", "8", "--batch-passes", str(args.passes),
               "--rr-depth", "3", "--half-indirect", "--coherent-pairs", "--compact-mesh"]

    def render(name, scale):
        src = folder/(name+".rt")
        path = folder/(name+".pfm")
        src.write_text(variant(args.scene, args.emitter, scale))
        subprocess.run([args.renderer.resolve(), src, path, *options], check=True)
        return read_pfm(path)

    low = render("off", 0.)
    high = render("full", 1.)
    save_pfm(folder/"off-xyz.pfm", low@XYZ.T)
    save_pfm(folder/"full-xyz.pfm", high@XYZ.T)
    report = dict(light=args.light, shade=args.shade, emitter=args.emitter,
                  units="relative D65 Y, not lux", options=options, levels=[])
    for percent in (0, 25, 50, 75, 100):
        q = percent/100
        sample = (1-q)*low+q*high
        lit, dark = measure(sample, args.light), measure(sample, args.shade)
        report["levels"].append(dict(scale=q, lit_y=lit, shade_y=dark,
                                     ratio=lit/dark if dark > 0 else None))
        Image.fromarray(display(sample, tone_map="aces")).save(folder/f"mix-{percent}.png")
        if percent == 50 and args.verify:
            control = render("control", q)
            delta = np.abs(sample-control)
            report["half_check"] = dict(mae=float(delta.mean()), maximum=float(delta.max()),
                                        lit_y=measure(control, args.light), shade_y=measure(control, args.shade))
    (folder/"sweep.json").write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    main()
