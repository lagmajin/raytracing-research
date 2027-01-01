"""Measure matched Studio light-layer energies before and after sample clamping."""
from pathlib import Path
import sys
import tempfile
import shutil
import numpy as np

root=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(root/'apps/ray_studio'),str(root/'tools')]
import resident


def measure(scene,api):
    with tempfile.TemporaryDirectory() as folder:
        layers=resident.transport(scene,Path(folder),dict(backend=api,depth=5),48)
        rows=scene.with_suffix('.wfl').read_text().splitlines()
        count=int(rows[0].split()[0])
        if count>=6 and float(rows[3].split()[7])==-1831:
            h,w=layers['Beauty'].shape[:2]
            stack=np.memmap(Path(folder)/'transport.pfm.layers',dtype='<f4',mode='r',shape=(count+3,h,w,4))
            draws,bonus,picks=stack[3:6,:,:,3].sum(axis=(1,2),dtype=np.float64)
            del stack
            dominant=int(float(rows[6].split()[11]))
            if draws>0 and 1<=dominant<=count:
                extra=bonus/draws
                base=(1-extra)/count
                print(api,'primary PMF',dominant,base+extra,'others each',base,'observed dominant',picks/draws)
        return {key:float(rgb.mean(axis=(0,1),dtype=np.float64)@[.2126,.7152,.0722])
                for key,rgb in layers.items() if key.startswith('light') or key in ('Beauty','transport_direct','transport_indirect')}


def main(scene):
    rows=scene.with_suffix('.wfl').read_text().splitlines()
    lamp=rows[2].split()
    if not (-1000<float(lamp[7])<=0 and float(lamp[11])<=0):
        raise ValueError('Expected ordinary Studio sample clamps')
    lamp[7]=lamp[11]='0'
    rows[2]=' '.join(lamp)
    # Relative map paths require a sibling copy. Never edit the source.
    with tempfile.NamedTemporaryFile(dir=scene.parent,suffix='.rt',delete=False) as tmp:
        clone=Path(tmp.name)
    side=clone.with_suffix('.wfl')
    try:
        shutil.copyfile(scene,clone)
        with side.open('x') as f:
            f.write('\n'.join(rows)+'\n')
        try:
            print('api layer unclamped clamped')
            for api in ('dxr','vulkan'):
                before=measure(clone,api)
                after=measure(scene,api)
                for key in before:
                    print(api,key,before[key],after[key])
        finally:
            side.unlink()
    finally:
        clone.unlink()


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve())
