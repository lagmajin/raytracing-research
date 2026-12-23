"""Create a display-only comparison PNG from linear PFM images."""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from reference import read_pfm

p = argparse.ArgumentParser()
p.add_argument("image")
p.add_argument("reference")
p.add_argument("--output", default="out/comparison.png")
p.add_argument("--exposure", type=float, default=1)
p.add_argument("--diff-scale", type=float, default=10)
args = p.parse_args()
a, b = read_pfm(args.image), read_pfm(args.reference)
if a.shape != b.shape:
    p.error("images must have the same dimensions")


def display(x):
    x = np.maximum(x * args.exposure, 0)
    x = x / (1+x)
    x = np.where(x <= 0.0031308, 12.92*x, 1.055*x**(1/2.4)-0.055)
    return np.uint8(np.clip(x*255+0.5, 0, 255))


diff = np.uint8(np.clip(np.abs(a-b)*args.diff_scale*255, 0, 255))
panels = [Image.fromarray(display(a)), Image.fromarray(display(b)), Image.fromarray(diff)]
w, h = panels[0].size
canvas = Image.new("RGB", (w*3, h+18), "black")
draw = ImageDraw.Draw(canvas)
for i, (panel, label) in enumerate(zip(panels, ("Render", "Reference", "Abs diff"))):
    canvas.paste(panel, (i*w, 18))
    draw.text((i*w+2, 2), label, fill="white")
path = Path(args.output)
path.parent.mkdir(parents=True, exist_ok=True)
canvas.save(path)
