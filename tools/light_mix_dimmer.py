"""Create an offline dimmer panel from an rt-light-lobes-v1 capture."""
from pathlib import Path
import argparse
import base64
import json
import numpy as np
from light_mix_compose import meter_values
from pfm import read_pfm
from transport_aov import LOBES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('meter', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.folder/'manifest.json').read_text())
    meter = json.loads(args.meter.read_text(encoding='utf-8-sig'))
    n = len(meter['lights'])
    sources = ['environment','remainder'] + [f'light{i}' for i in range(n)]
    if not n or manifest.get('sources') != sources or manifest.get('lobes') != list(LOBES):
        parser.error('meter and light/lobe capture do not match')
    h,w = manifest['height'],manifest['width']
    step = max(1,(w+639)//640)
    d,r = meter_values(meter, np.ones((n,3)))
    layers = []
    for source in sources:
        image = np.zeros((h,w,3), np.float32)
        for name in LOBES:
            image += read_pfm(args.folder/f'{source}.{name}.pfm', dtype=np.float32)
        rows,cols = np.arange(0,h,step), np.arange(0,w,step)
        small = np.add.reduceat(np.add.reduceat(image,rows,axis=0),cols,axis=1)
        small /= np.minimum(step,h-rows)[:,None,None]*np.minimum(step,w-cols)[None,:,None]
        if source=='environment':
            sky = small
            continue
        if source=='remainder':
            small += sky
        # Square-root encoding preserves dim components. Decode before mixing.
        raw = np.rint(np.sqrt(np.clip(small,0,64))*8191).astype('<u2')
        layers.append(base64.b64encode(raw.tobytes()).decode())
    point = np.asarray(meter['point_m'], dtype=float)
    if point.shape != (3,) or not np.isfinite(point).all():
        parser.error('invalid meter point')
    data = dict(w=len(cols),h=len(rows),layers=layers,d=d.tolist(),r=r.tolist(),point=point.tolist())
    html = Path(__file__).with_suffix('.html').read_text(encoding='utf8')
    with args.output.open('x',encoding='utf8') as f:
        f.write(html.replace('/*DATA*/',json.dumps(data,allow_nan=False)))


if __name__=='__main__':
    main()
