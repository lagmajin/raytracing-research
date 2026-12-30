"""Read the final linear images using the Mitsuba environment, save full-size previews."""
import json
import re
import statistics
from pathlib import Path
import mitsuba as mi
import numpy as np

mi.set_variant('scalar_rgb')
root=Path('out/authored')


def read(name,kind):
    suffix='pfm' if kind=='custom' else 'exr'
    b=mi.Bitmap(str(root/f'{name}-{kind}.{suffix}'))
    a=np.asarray(b.convert(mi.Bitmap.PixelFormat.RGB,mi.Struct.Type.Float32,False)).copy()
    if a.shape!=(1080,1920,3) or not np.isfinite(a).all():
        raise ValueError((name,kind,a.shape))
    return a


def blocks(x):
    return (x @ [.2126,.7152,.0722]).reshape(135,8,240,8).transpose(0,2,1,3).reshape(-1,64)


def metrics(image,ref):
    x,y=blocks(image),blocks(ref)
    a,b=x.mean(1),y.mean(1)
    cov=((x-a[:,None])*(y-b[:,None])).mean(1)
    ssim=((2*a*b+.01**2)/(a*a+b*b+.01**2)*(2*cov+.03**2)/(x.var(1)+y.var(1)+.03**2))
    return dict(rmse=float(np.sqrt(np.mean((image.astype(float)-ref)**2))),
                block_ssim=float(ssim.mean()),mean=float(image.mean()),peak=float(image.max()))


results={}
for name in ('kitchen','classroom','junkshop'):
    times=json.loads((root/f'{name}.json').read_text())
    times['port']=json.loads((root/f'{name}-port.json').read_text())
    ref=read(name,'ref')
    results[name]={}
    previews=[]
    for kind in ('custom','native','port','ref'):
        x=read(name,kind)
        row=metrics(x,ref)
        row.update(seconds=times[kind],median_s=statistics.median(times[kind]))
        if kind=='custom':
            logs=[(root/f'{name}-custom-{i}.log').read_text(errors='replace') for i in range(3)]
            row['gpu_ms']=[float(re.search(r'(?:gpu_dispatch_ms|workload_ms)=([.0-9]+)',log)[1]) for log in logs]
        if name=='classroom' and kind in ('native','custom','ref'):
            # Four visible lamp centers from the fixed 16:9 camera.
            row['lamp_mean']=[float(x[y-8:y+8,u-8:u+8].mean()) for u,y in
                              [(252,151),(591,278),(1112,80),(1195,246)]]
            assert min(row['lamp_mean'])>1, 'check for dark or hidden lamp shades'
        results[name][kind]=row
        print(name,kind,round(row['median_s'],4),round(row['rmse'],6),round(row['block_ssim'],6),row.get('lamp_mean',''))
        # Same exposure for all four frames of each scene.
        scaled=x*(.25 if name=='kitchen' else 1.)
        preview=mi.Bitmap(scaled).convert(mi.Bitmap.PixelFormat.RGB,mi.Struct.Type.UInt8,True)
        preview.write(str(root/f'{name}-{kind}.png'))
        previews.append(np.array(preview))
    mi.Bitmap(np.vstack([np.hstack(previews[:2]),np.hstack(previews[2:])])).write(str(root/f'{name}-grid.png'))
(root/'report.json').write_text(json.dumps(results,indent=2)+'\n')
