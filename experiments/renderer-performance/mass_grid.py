"""Compare temporal proposal mass, octant ordering and paired emitter samples."""
import frame_grid as f
from pathlib import Path
import numpy as np
import json, sys
root=f.root=f.g.root=Path('out/mass-grid')
root.mkdir(exist_ok=True)
variants={'plain':[], 'history':['GRID','FREQUENCY'], 'weighted':['GRID','FREQUENCY','WEIGHTED'],
          'octant':['RADIX','DIGITS','OCTANT'], 'pair':['AREA_PAIR'],
          'combined':['GRID','FREQUENCY','WEIGHTED','RADIX','DIGITS','OCTANT','AREA_PAIR']}
f.modes=list(variants)
controls={'plain':[], 'digits':['RADIX','DIGITS'], 'history':variants['history'], 'weighted':variants['weighted'], 'rank':['AREA_RANK'],
          'ranked':variants['weighted']+['AREA_RANK']}
def build(extra=False):
    if not extra: f.g.build('base')
    for prefix in ('','pan-'):
        for mode,flags in (controls if extra else variants).items():
            if extra and mode in variants: continue
            keys=['FRAME_PAIR']+flags+(['PAN'] if prefix else [])
            f.g.build(prefix+mode,['-DWF_'+k+'=1' for k in keys])
def quality(api,scene,mode):
    def read(key):
        data=(root/f'{api}-{scene}-{key}.pfm').read_bytes()
        return np.frombuffer(data.split(b'\n',3)[-1],dtype='<f4').reshape(-1,3)
    ref=read('base-32')
    prefix='pan-' if scene=='moved' else ''
    x=read(prefix+mode+'-20')
    err=np.abs(x-ref)
    energy=np.mean(err**2,axis=1)
    return float(np.mean(err,dtype=np.float64)), float(energy.max()/energy.sum(dtype=np.float64))

def report(extra=False):
    for api in ('dx','vk'):
        suffix='-check' if extra else ''
        rows=json.loads((root/(api+suffix+'.json')).read_text())
        for scene in ('kitchen','moved'):
            data=[r for r in rows if r['scene']==scene]
            assert len({r['sha'] for r in data if r['mode'] in ('plain','octant','digits')})==1
            for mode in (controls if extra else variants):
                group=[r for r in data if r['mode']==mode]
                assert len(group)==2 and group[0]['sha']==group[1]['sha']
                ts=np.array([r['frames'][2:] for r in group])
                assert ts.shape==(2,8) and np.all(ts>0)
                def avg(k): return np.mean([r[k] for r in group])
                mae,peak=quality(api,scene,mode)
                print(f"|{api} {scene}|{mode}|{avg('ms'):.4f}|{np.percentile(ts,95):.4f}|{avg('mse'):.7f}|{mae:.6f}|{peak*100:.2f}|{avg('mib'):.2f}|")
def shortlist():
    # Isolate the queue change from the sampling change.
    f.g.build('ordered',['-DWF_'+k+'=1' for k in ['FRAME_PAIR','GRID','FREQUENCY','WEIGHTED','RADIX','DIGITS','OCTANT']])
    rows=[]
    for api,previous in [('dx','history'),('vk','digits')]:
        reference=np.frombuffer((root/f'{api}-kitchen-base-32.pfm').read_bytes().split(b'\n',3)[3],dtype='<f4')
        for m in [previous,'weighted','ordered','octant','octant','ordered','weighted',previous]:
            x,r=f.g.run(api,'kitchen',m,20)
            times=np.array(r.pop('times')).reshape(-1,2).sum(axis=1)
            r.update(frames=times.tolist(),ms=float(np.median(times[2:])),mse=float(np.mean((x-reference)**2,dtype=np.float64)))
            print(api,m,r['ms'],r['sha'][:8],flush=True)
            rows.append(r)
            (root/'shortlist.json').write_text(json.dumps(rows,indent=2)+'\n')
        for family in [('ordered','weighted'),('octant','digits')]:
            assert len({r['sha'] for r in rows if r['api']==api and r['mode'] in family})==1
def motion():
    rows=[]
    ref=np.frombuffer((root/'vk-moved-base-32.pfm').read_bytes().split(b'\n',3)[3],dtype='<f4')
    for mode in ('rank','plain','plain','rank'):
        x,r=f.g.run('vk','moved','pan-'+mode,20)
        times=np.array(r.pop('times')).reshape(-1,2).sum(axis=1)
        r.update(mode=mode,frames=times.tolist(),ms=float(np.median(times[2:])),mse=float(np.mean((x-ref)**2,dtype=np.float64)))
        rows.append(r)
        print(mode,r['ms'],r['sha'][:8],flush=True)
    (root/'motion.json').write_text(json.dumps(rows,indent=2)+'\n')
if __name__=='__main__':
    op=sys.argv[1]
    if op=='selected':
        api,scene=sys.argv[2:4]
        if api not in ('dx','vk') or scene not in ('kitchen','moved'):
            raise ValueError('expected dx|vk kitchen|moved')
        mode='weighted' if scene=='kitchen' else ('pan-rank' if api=='vk' else 'pan-plain')
        _,r=f.g.run(api,scene,mode,20)
        expected=json.loads((root/(api+'-check.json')).read_text())
        assert any(a['scene']==scene and a['mode']==mode.removeprefix('pan-') and a['sha']==r['sha'] for a in expected)
        print(mode,np.median(np.array(r['times']).reshape(-1,2).sum(axis=1)[2:]),r['sha'][:8])
    elif op=='build': build()
    elif op=='motion': motion()
    elif op=='shortlist': shortlist()
    elif op=='extra': build(True)
    elif op=='check':
        api=sys.argv[2]
        f.modes=list(controls)
        # Write the control series separately.
        f.bench(api,'-check')
    elif op=='report': report()
    elif op=='detail': report(True)
    else: f.bench(op)
