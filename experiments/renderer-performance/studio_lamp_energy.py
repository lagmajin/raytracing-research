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


def tile_means(rgb,edge=32):
    """Linear luminance per tile, including partial edge tiles."""
    h,w=rgb.shape[:2]
    y=np.arange(0,h,edge)
    x=np.arange(0,w,edge)
    lum=rgb@np.array([.2126,.7152,.0722],dtype='f')
    sums=np.add.reduceat(np.add.reduceat(lum,y,axis=0,dtype=np.float64),x,axis=1)
    return sums/np.outer(np.minimum(h-y,edge),np.minimum(w-x,edge))


def spatial_profile(rows,tiles,width,height):
    """Encode a 4x4 pilot mask for the largest shadowless panel deficit."""
    count=int(rows[0].split()[0])
    if count<10 or float(rows[10].split()[7])!=-1834:
        raise ValueError('Spatial profile requires the Studio Gaussian metadata lane')
    best=0.
    result=list(rows)
    for i in range(1,min(count,64)+1):
        if float(rows[i].split()[3])!=4:
            continue
        loss=np.maximum(tiles[f'light{i}'][2],0)
        if loss.shape!=((height+31)//32,(width+31)//32) or not np.isfinite(loss).all():
            raise ValueError('Invalid spatial pilot')
        y,x=np.indices(loss.shape)
        area=np.minimum(32,height-32*y)*np.minimum(32,width-32*x)
        cell=np.minimum(3,(32*y+16)*4//height)*4+np.minimum(3,(32*x+16)*4//width)
        bins=np.bincount(cell.ravel(),weights=(loss*area).ravel(),minlength=16)
        if bins.sum()>best:
            best=bins.sum()
            mask=sum(1<<j for j,v in enumerate(bins) if v>=best/16)
            fields=rows[10].split()
            fields[7]=str((64+i-1)*65536+mask)
            result[10]=' '.join(fields)
    return result


def measure(scene,api,tiles=None):
    with tempfile.TemporaryDirectory() as folder:
        layers=resident.transport(scene,Path(folder),dict(backend=api,depth=5),48)
        rows=scene.with_suffix('.wfl').read_text().splitlines()
        count=int(rows[0].split()[0])
        if count>=6 and float(rows[3].split()[7])==-1831:
            h,w=layers['Beauty'].shape[:2]
            stack=np.memmap(Path(folder)/'transport.pfm.layers',dtype='<f4',mode='r',shape=(count+3,h,w,4))
            draws,bonus,picks=stack[3:6,:,:,3].sum(axis=(1,2),dtype=np.float64)
            if count>=10:
                solar=stack[6:10,:,:,3].mean(axis=(1,2),dtype=np.float64)
                print(api,'solar Y direct indirect bsdf-direct bsdf-indirect',*solar)
            del stack
            slot=float(rows[6].split()[11])
            dominant=max(1,int(slot) if slot>=0 else int(-slot)&15)
            if draws>0 and dominant<=count:
                print(api,'primary PMF',dominant,bonus/draws,'observed',picks/draws,'draws',draws)
        if tiles is not None:
            for key,rgb in layers.items():
                if key.startswith('light') or key in ('Beauty','transport_direct','transport_indirect'):
                    tiles[key]=tile_means(rgb)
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


def proposal_profile(rows,mode):
    """Ablate discrete lamp bonuses independently of emitter sampling and clamp."""
    if mode not in ('sun-only','indirect-sun','uniform','tempered-sun','strong-sun','sun-mis','projected-sun'):
        raise ValueError('Unknown proposal')
    count=int(rows[0].split()[0])
    if count<7 or float(rows[3].split()[7])!=-1831:
        raise ValueError('Expected Studio daylight guide with at least seven lights')
    result=list(rows)
    primary=rows[6].split()
    sky=rows[7].split()
    index=float(sky[7])
    if mode in ('sun-mis','projected-sun'):
        sid=int(index)
        step=.125 if mode=='sun-mis' else .0625
        if not 1<=sid<=count or index*16!=round(index*16) or int(index*16)&int(step*16) or float(primary[11])<0:
            raise ValueError('Expected an unadapted daylight sun selection')
        lamp=list(map(float,rows[sid].split()))
        if lamp[3] not in (2,6) or not 1e-6<lamp[15]<=1:
            raise ValueError('Expected a finite sun disk')
        sky[7]=str(index+step)
        result[7]=' '.join(sky)
        return result
    if not index.is_integer() or not 0<=index<=count:
        raise ValueError('Expected original sun ID')
    if mode not in ('tempered-sun','strong-sun'):
        primary[11]='0'
    if mode=='uniform':
        sky[7]='0'
    elif mode=='strong-sun' and index:
        sky[7]=str(index+.75)
    elif mode=='tempered-sun' and index:
        sky[7]=str(index+.25)
    elif mode=='indirect-sun' and index:
        sky[7]=str(index+.5)
    result[6]=' '.join(primary)
    result[7]=' '.join(sky)
    return result


def write_probe(scene,mode):
    rows=proposal_profile(scene.with_suffix('.wfl').read_text().splitlines(),mode)
    dest=scene.with_name(scene.stem+'-'+mode+'.rt')
    side=dest.with_suffix('.wfl')
    with side.open('x') as f:
        f.write('\n'.join(rows)+'\n')
    try:
        with dest.open('xb') as f:
            f.write(scene.read_bytes())
    except Exception:
        side.unlink()
        raise
    print(dest)


def main(scene,allocate=False,budget=4,backend=None,raw=False,spatial=None,correct=False):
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
                pre,post=({}, {}) if spatial else (None,None)
                before=measure(clone,api,pre)
                after=measure(scene,api,post)
                if spatial:
                    spatial.mkdir(exist_ok=True,parents=True)
                    with (spatial/(api+'-loss.npz')).open('xb') as stream:
                        np.savez_compressed(stream,edge=32,**{k:np.stack([pre[k],post[k],pre[k]-post[k]]) for k in pre})
                for key in before:
                    print(api,key,before[key],after[key],'loss',before[key]-after[key])
                if allocate or correct:
                    if correct:
                        with scene.open() as source:
                            name,w,h=source.readline().split()
                        if name!='size':
                            raise ValueError('Expected Studio size header')
                        with np.load(spatial/(api+'-loss.npz')) as tiles:
                            result=spatial_profile(original,tiles,int(w),int(h))
                    else:
                        result=allocation(original,before,after,budget,raw)
                    dest=scene.with_name(scene.stem+('-spatial-' if correct else '-adaptive-')+api+'.rt')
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
    parser.add_argument('--spatial',type=Path,help='Save unclamped, clamped and lost linear luminance by light and 32px tile')
    parser.add_argument('--allocate',action='store_true')
    parser.add_argument('--raw-loss',action='store_true',help='Do not discount nearly extinguished lamps')
    parser.add_argument('--budget',type=int,default=4)
    parser.add_argument('--backend',choices=['dxr','vulkan'])
    parser.add_argument('--correct-spatial',action='store_true',help='Write a sibling scene with bounded partial clamp recovery')
    parser.add_argument('--write-proposal',choices=['sun-only','indirect-sun','uniform'],
                        help='Only write a sibling scene with the specified daylight proposal')
    args=parser.parse_args()
    if args.write_proposal:
        if args.allocate or args.correct_spatial or args.spatial or args.backend or args.raw_loss:
            parser.error('Use --write-proposal separately from measurement')
        write_probe(args.scene.resolve(),args.write_proposal)
        sys.exit(0)
    if args.correct_spatial and (not args.spatial or args.allocate):
        parser.error('--correct-spatial requires --spatial and excludes --allocate')
    main(args.scene.resolve(),args.allocate,args.budget,args.backend,args.raw_loss,args.spatial,args.correct_spatial)
