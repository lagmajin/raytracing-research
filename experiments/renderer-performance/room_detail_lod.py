"""Full HD A/B, run from repository root."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from room_ray_lod import draw, out

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--api", choices=("dxr","vulkan"))
args = parser.parse_args()
report = Path("docs/measurements/detail-lod.json")
results = json.loads(report.read_text()) if args.api and report.exists() else {}
for api in ([args.api] if args.api else ("dxr","vulkan")):
    for room in ("bathroom","kitchen"):
        key = api+"-"+room
        rows = results[key] = []
        for level in ("ref","default","quality","combo","shader","texture","both","combo","quality","default"):
            x,ms = draw(api,room,level,True)
            if level=="ref":
                ref=x
                continue
            if not rows:
                base=x
            z=np.maximum(x,0)
            view=((z/(1+z))**(1/2.2)*255).round().astype(np.uint8)
            Image.fromarray(view).save(out/f"{key}-{level}.png")
            rows.append(dict(mode=level,ms=ms,mse=float(np.mean((x-ref)**2)),
                             delta=float(np.mean(abs(x-base))),changed=int(np.any(x!=base,axis=2).sum())))
            print(key,rows[-1],flush=True)
        report.write_text(json.dumps(results,indent=2)+"\n",newline="\n")
