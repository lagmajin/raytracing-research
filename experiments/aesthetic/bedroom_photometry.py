"""Record relative XYZ and edge positions separately from the display transform.

Example: python experiments/aesthetic/bedroom_photometry.py RESULTS NEW_DIR
         --roi X Y WIDTH HEIGHT --axis y
All coordinates use a top-left origin. This is not an illuminance meter.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from bedroom_effects import display, read_pfm, save_pfm
from bedroom_refined import rolloff

# Linear Rec.709 / sRGB, D65, relative white Y = 1.
XYZ = np.array([[.4124564, .3575761, .1804375],
                [.2126729, .7151522, .0721750],
                [.0193339, .1191920, .9503041]])


def edge(y, roi, axis):
    x0, y0, w, h = roi
    if min(x0, y0) < 0 or min(w, h) < 1 or x0+w > y.shape[1] or y0+h > y.shape[0]:
        raise ValueError("ROI must be inside the image")
    trace = y[y0:y0+h, x0:x0+w].mean(axis=0 if axis == "x" else 1)
    if len(trace) < 6:
        raise ValueError("need at least six samples along the chosen axis")
    smoothed = np.convolve(trace, np.array([1, 4, 6, 4, 1])/16, mode="valid")
    delta = np.diff(smoothed)
    i = int(np.argmax(np.abs(delta)))
    if abs(delta[i]) < 1e-12:
        return dict(position=None, slope=0.)
    origin = x0 if axis == "x" else y0
    return dict(position=origin+i+2.5, slope=float(delta[i]))


def analyze(folder, dest, roi, axis):
    settings = json.loads((folder/"settings.json").read_text())
    source = folder/"transport.pfm"
    if not source.exists():
        source = folder/"original.pfm"
    transport = read_pfm(source)
    camera = read_pfm(folder/"final.pfm")
    encoded = np.asarray(Image.open(folder/"final.png").convert("RGB"))
    if camera.shape != transport.shape or camera.shape != encoded.shape:
        raise ValueError("image sizes differ")
    if not np.isfinite(camera).all() or not np.isfinite(transport).all():
        raise ValueError("nonfinite input")
    tone = settings["order"][-1]
    image = rolloff(camera) if settings["highlight_rolloff"] else camera
    predicted = display(image, tone_map=tone)
    discrepancy = int(np.abs(predicted.astype(int)-encoded).max())
    if discrepancy:
        raise ValueError(f"display reconstruction differs by {discrepancy} levels")
    xyz = transport @ XYZ.T
    srgb = encoded/255.
    linear = np.where(srgb <= .04045, srgb/12.92, ((srgb+.055)/1.055)**2.4)
    stages = {"transport": xyz[..., 1], "camera": camera @ XYZ[1],
              "display_linear": linear @ XYZ[1]}
    report = dict(source=source.name, xyz_channels=["X", "Y", "Z"], xyz_matrix=XYZ.tolist(),
                  units="relative, Rec.709 D65, no absolute lux calibration",
                  exposure_multiplier=1., tone_map=tone, order=settings["order"],
                  highlight_rolloff=settings["highlight_rolloff"], png_max_error=discrepancy,
                  roi=roi, axis=axis, coordinate="top-left pixel center = (0,0)",
                  levels={k: dict(mean=float(y.mean()), gradient=edge(y, roi, axis) if roi else None)
                          for k, y in stages.items()})
    dest.mkdir(parents=True)
    save_pfm(dest/"transport-xyz.pfm", xyz)
    (dest/"analysis.json").write_text(json.dumps(report, indent=2)+"\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--roi", type=int, nargs=4)
    parser.add_argument("--axis", choices=["x", "y"], default="y")
    args = parser.parse_args()
    print(json.dumps(analyze(args.folder, args.dest, args.roi, args.axis)["levels"]))
