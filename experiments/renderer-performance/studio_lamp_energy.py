"""Measure matched Studio light-layer energies before and after sample clamping."""
from pathlib import Path
import sys
import argparse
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
            if draws>0 and 1<=dominant<=count and float(rows[6].split()[11])==dominant:
                extra=bonus/draws
                base=(1-extra)/count
                print(api,'primary PMF',dominant,base+extra,'others each',base,'observed dominant',picks/draws)
        return {key:float(rgb.mean(axis=(0,1),dtype=np.float64)@[.2126,.7152,.0722])
                for key,rgb in layers.items() if key.startswith('light') or key in ('Beauty','transport_direct','transport_indirect')}



def allocation(rows,before,after,budget=4,raw=False):
    """Reserve a bounded share for the two largest positive AOV deficits."""
    count=int(rows[0].split()[0])
    if not 6<=count<=15 or float(rows[3].split()[7])!=-1831:
        raise ValueError('Expected 6..15 Studio lamps with a window guide')
    if not 1<=budget<=16:
        raise ValueError('Expected a budget of 1..16 units of 1/64')
    fields=rows[6].split()
    slot=float(fields[11])
    leader=int(slot)
    local=round((slot-leader)*256)
    if not 0<=leader<=count or not 0<=local<=count or slot<0:
        raise ValueError('Invalid or already adapted guide')
    losses=[]
    for i in range(1,count+1):
        key=f'light{i}'
        loss=before[key]-after[key]
        if not np.isfinite(loss):
            raise ValueError('Nonfinite light pilot')
        # An almost completely clipped pilot can be dominated by one path.
        retained=min(1.,max(0.,after[key]/before[key])) if before[key]>0 else 0.
        losses.append((max(0.,loss)*(1. if raw else retained),i))
    (a,ia),(b,ib)=sorted(losses,reverse=True)[:2]
    if not a:
        return list(rows)
    # Square-root weighting prevents a single bright outlier monopolizing the bonus.
    pa=min(15,round(budget*np.sqrt(a)/(np.sqrt(a)+np.sqrt(b))))
    pb=budget-pa if b else 0
    word=leader|(local<<4)|(ia<<8)|(ib<<12)|(pa<<16)|(pb<<20)
    fields[11]=str(-word)
    result=list(rows)
    result[6]=' '.join(fields)
    return result


def main(scene,allocate=False,budget=4,backend=None,raw=False):
    rows=scene.with_suffix('.wfl').read_text().splitlines()
    original=list(rows)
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
            for api in ([backend] if backend else ('dxr','vulkan')):
                before=measure(clone,api)
                after=measure(scene,api)
                for key in before:
                    print(api,key,before[key],after[key],'loss',before[key]-after[key])
                if allocate:
                    result=allocation(original,before,after,budget,raw)
                    dest=scene.with_name(scene.stem+'-adaptive-'+api+'.rt')
                    with dest.with_suffix('.wfl').open('x') as f:
                        f.write('\n'.join(result)+'\n')
                    with dest.open('xb') as f:
                        f.write(scene.read_bytes())
                    print('adaptive scene',dest)
        finally:
            side.unlink()
    finally:
        clone.unlink()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene',type=Path)
    parser.add_argument('--allocate',action='store_true')
    parser.add_argument('--raw-loss',action='store_true',help='Do not discount nearly extinguished lamps')
    parser.add_argument('--budget',type=int,default=4)
    parser.add_argument('--backend',choices=['dxr','vulkan'])
    args=parser.parse_args()
    main(args.scene.resolve(),args.allocate,args.budget,args.backend,args.raw_loss)
