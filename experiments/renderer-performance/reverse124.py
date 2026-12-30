"""Reverse #124 shader slot order on the last Vulkan evaluation seed."""
import argparse
import json
import numpy as np
from pathlib import Path
from mis_live130 import session,measure
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
args=parser.parse_args()
args.room=Path('out/interiors/kitchen')
args.triangles=True
files=[args.out/f'vulkan-{k}.bin' for k in (4,2,1,0)]
with session('vulkan',args,files,'reversed') as frame:
    for slot in range(4):
        frame(slot)
    blocks=measure(frame,[2,3],12,12)
    rows={k:np.percentile(blocks[i],[50,95,99]).tolist() for i,k in [(2,'balance'),(3,'power')]}
    print(rows)
    (args.out/'reverse.json').write_text(json.dumps(rows,indent=2))
