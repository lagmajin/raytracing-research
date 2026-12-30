"""Resident two-sample frame batches. Run build, dx, vk, report."""
from pathlib import Path
import sys, json, numpy as np
import grid_wave as g

root=g.root=Path('out/frame-grid')
root.mkdir(exist_ok=True)
modes=['plain','direction','digits','fresh','history','combo']
def build():
    g.build('base')
    for moving in (False,True):
        for m in modes:
            flags=['-DWF_FRAME_PAIR=1']
            if moving: flags.append('-DWF_PAN=1')
            if m in ('direction','digits','combo'): flags.append('-DWF_RADIX=1')
            if m in ('digits','combo'): flags.append('-DWF_DIGITS=1')
            if m in ('fresh','history','combo'): flags.append('-DWF_GRID=1')
            if m in ('history','combo'): flags.append('-DWF_FREQUENCY=1')
            g.build(('pan-' if moving else '')+m,flags)

def bench(api,suffix=''):
    rows=[]
    for scene in ('kitchen','moved'):
        ref,_=g.run(api,scene,'base',32)
        for order in (modes,modes[::-1]):
            for mode in order:
                x,r=g.run(api,scene,('pan-' if scene!='kitchen' else '')+mode,20)
                frames=np.array(r.pop('times')).reshape(-1,2).sum(axis=1)
                r.update(mode=mode,frames=frames.tolist(),ms=float(np.median(frames[2:])),
                         mse=float(np.mean((x-ref)**2,dtype=np.float64)))
                rows.append(r)
                print(scene,mode,r['ms'],r['mib'],r['mse'],r['sha'][:8],flush=True)
                (root/(api+suffix+'.json')).write_text(json.dumps(rows,indent=2)+'\n')
def controls():
    # Keep the same world cells and per-frame RNG for forced refresh.
    for prefix in ('','pan-'):
        flags=['-DWF_GRID=1','-DWF_FRAME_PAIR=1','-DWF_FREQUENCY=1']
        if prefix: flags.append('-DWF_PAN=1')
        g.build(prefix+'refresh',flags+['-DWF_REFRESH=1'])
        g.build(prefix+'repeat',flags)
def verify(api):
    rows=[]
    for scene in ('kitchen','moved'):
        data=(root/f'{api}-{scene}-base-32.pfm').read_bytes()
        ref=np.frombuffer(data.split(b'\n',3)[-1],dtype='<f4')
        for mode in ('refresh','repeat','plain','plain','repeat','refresh'):
            x,r=g.run(api,scene,('pan-' if scene!='kitchen' else '')+mode,20)
            frames=np.array(r.pop('times')).reshape(-1,2).sum(axis=1)
            r.update(mode=mode,frames=frames.tolist(),ms=float(np.median(frames[2:])),
                     mse=float(np.mean((x-ref)**2,dtype=np.float64)))
            rows.append(r)
            print(scene,mode,r['ms'],r['mse'],r['sha'][:8],flush=True)
            (root/(api+'-control.json')).write_text(json.dumps(rows,indent=2)+'\n')
def report():
    for api in ('dx','vk'):
        rows=json.loads((root/(api+'.json')).read_text())
        control=json.loads((root/(api+'-control.json')).read_text())
        assert len(rows)==24 and len(control)==12
        for scene in ('kitchen','moved'):
            group=[r for r in rows if r['scene']==scene]
            group.extend(r for r in control if r['scene']==scene)
            for family in [('plain','direction','digits'),('fresh',),('history','combo','repeat'),('refresh',)]:
                assert len({r['sha'] for r in group if r['mode'] in family})==1,(api,scene,family)
            for mode in modes+['refresh','repeat']:
                a=[r for r in group if r['mode']==mode]
                assert len(a)==(4 if mode=='plain' else 2)
                def mean(k): return np.mean([r[k] for r in a])
                times=np.array([r['frames'][2:] for r in a])
                assert times.shape==(len(a),8) and np.all(times>0)
                print(f"|{api} {scene}|{mode}|{mean('ms'):.4f}|{np.percentile(times,95):.4f}|{mean('mse'):.7f}|{mean('mib'):.2f}|")
if __name__=='__main__':
    task=sys.argv[1]
    if task=='build': build()
    elif task=='controls': controls()
    elif task=='verify': verify(sys.argv[2])
    elif task=='selected':
        api,scene=sys.argv[2:4]
        if api not in ('dx','vk') or scene not in ('kitchen','moved'):
            raise ValueError('expected dx|vk kitchen|moved')
        mode={'dx':'history','vk':'digits'}[api] if scene=='kitchen' else 'pan-plain'
        _,r=g.run(api,scene,mode,20)
        print(mode,np.median(np.array(r['times']).reshape(-1,2).sum(axis=1)[2:]),r['sha'])
    elif task=='report': report()
    else: bench(task)
