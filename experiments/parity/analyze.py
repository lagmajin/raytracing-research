"""Linear RGB RMSE and non-overlapping 8x8 luminance SSIM, no exposure fit."""
import json
from pathlib import Path
import numpy as np
from PIL import Image


def metrics(x, ref):
    if x.shape != ref.shape or not np.isfinite(x).all():
        raise ValueError('Invalid RGB buffer')

    def blocks(a):
        y = a @ [.2126,.7152,.0722]
        return y[:536].reshape(67,8,120,8).transpose(0,2,1,3).reshape(-1,64)

    a,b = blocks(x), blocks(ref)
    u,v = a.mean(1),b.mean(1)
    cov = ((a-u[:,None])*(b-v[:,None])).mean(1)
    score = ((2*u*v+.01**2)/(u*u+v*v+.01**2) *
             (2*cov+.03**2)/(a.var(1)+b.var(1)+.03**2))
    return dict(mean=float(x.mean()),rmse=float(np.sqrt(np.mean((x-ref)**2))),ssim=float(score.mean()))


report = {}
for scene in ('kitchen','classroom','junkshop'):
    root = Path('out/parity')/scene
    with (root/'dxr.pfm').open('rb') as f:
        assert [f.readline().strip() for _ in range(3)] == [b'PF',b'960 540',b'-1.0']
        dxr = np.fromfile(f,'<f4').reshape(540,960,3)[::-1]
    images = dict(dxr=dxr,cycles=np.load(root/'cycles8.npy'),mi=np.load(root/'mi8.npy'),
                  reference=np.load(root/'mi256.npy'))
    times = json.loads((root/'times.json').read_text())
    report[scene] = {}
    for key,x in images.items():
        row = metrics(x.astype(float),images['reference'].astype(float))
        if key in times:
            row.update(seconds=times[key],median_s=float(np.median(times[key])))
        if key == 'dxr':
            row.update(json.loads((root/'gpu.json').read_text()))
        report[scene][key] = row
        print(scene,key,*[round(row[k],6) for k in ('mean','rmse','ssim')],row.get('median_s'))
    grid = np.vstack([np.hstack(pair) for pair in (list(images.values())[:2],list(images.values())[2:])])
    Image.fromarray(np.rint(255*np.clip(grid,0,1)**(1/2.2)).astype('uint8')).save(root/'comparison.png')
Path('out/parity/results.json').write_text(json.dumps(report,indent=2)+'\n')
