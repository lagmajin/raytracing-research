"""Build 1:1 before/after sheets and report display-space errors from room_detail_lod."""
import json
from pathlib import Path
from statistics import mean

import numpy as np
from PIL import Image

out = Path("out/transport")
data = json.loads(Path("docs/measurements/detail-lod.json").read_text())
for key, rows in data.items():
    def average(mode, field):
        return mean(r[field] for r in rows if r["mode"] == mode)

    sheet = Image.new("RGB", (3840, 1080))
    for i, mode in enumerate(("default", "combo")):
        with Image.open(out / f"{key}-{mode}.png") as image:
            assert image.size == (1920, 1080)
            sheet.paste(image, (1920*i, 0))
    sheet.save(out / f"{key}-compare.png")
    pixels = np.asarray(sheet, dtype=np.float32)
    diff = abs(pixels[:, :1920] - pixels[:, 1920:])
    sheet.thumbnail((640, 180))
    sheet.save(out / f"{key}-preview.png")
    modes = ("default", "quality", "both", "combo")
    ms = [average(m, "ms") for m in modes]
    mse = [average(m, "mse") for m in modes]
    print(key, "ms", *(round(x, 2) for x in ms), "mse", *(round(x, 6) for x in mse),
          "time saved %", round(100*(1-ms[-1]/ms[0]), 2),
          "MSE change %", round(100*(mse[-1]/mse[0]-1), 2),
          "display MAE", round(float(diff.mean()), 3))
