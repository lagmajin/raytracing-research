"""Counterbalance DXR shader slots, including a zero attenuation control."""
import argparse
from pathlib import Path
import json
import numpy as np
from mis_live130 import session

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path,help='output of opsr125.py --extended-dxr')
args=parser.parse_args()
args.room=Path('out/interiors/kitchen')
args.seed=151
results=[]
for j in range(4):
    order=['None','0','32','16']
    order=order[j:]+order[:j]
    with session('dxr',args,[args.out/f'dxr-0-{k}.bin' for k in order],'slot') as frame:
        times={k:[] for k in order}
        for b in range(8):
            for i in range(4):
                slot=(b+i if b%2==0 else b-i)%4
                for _ in range(3):
                    frame(slot)
                times[order[slot]].extend(frame(slot) for _ in range(12))
        row={k:float(np.median(v)) for k,v in times.items()}
        results.append(row)
        print(row,flush=True)
(args.out/'slots.json').write_text(json.dumps(results,indent=2))
