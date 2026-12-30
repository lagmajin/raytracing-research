"""Compare final-bounce next-event estimation policies in resident batches."""
import shadow_motion as m
import json, sys
from pathlib import Path
import numpy as np
root=m.root=m.g.root=m.g.f.g.root=Path('out/direct-budget')
root.mkdir(exist_ok=True)
variants={'native':[], 'reuse':['DI_RES'], 'budget':['DI_RR'], 'both':['DI_RES','DI_RR']}
if '--guard' in sys.argv:
    root=m.root=m.g.root=m.g.f.g.root=Path('out/direct-guard')
    root.mkdir(exist_ok=True)
    variants={'native':[], 'guard':['DI_RES','DI_RR','DI_GUARD']}
def flags(scene,mode):
    if mode=='ref': return []
    return ['FRAME_PAIR','GRID','FREQUENCY','WEIGHTED']+(['MOVING_SHADE'] if scene=='dynamic' else [])+variants[mode]
m.flags=flags
m.modes=lambda scene:list(variants)
if __name__=='__main__':
    op=sys.argv[1]
    if op=='build':
        for scene in ('dynamic','kitchen'):
            for mode in ['ref']+list(variants):
                keys=flags(scene,mode) if mode!='ref' else (['MOVING_SHADE'] if scene=='dynamic' else [])
                m.g.f.g.build(scene+'-'+mode,['-DWF_'+k+'=1' for k in keys])
    elif op=='bench':
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'): m.bench(api,scene)
    elif op=='build-count':
        for scene in ('dynamic','kitchen'):
            for mode in variants:
                m.g.f.g.build(scene+'-count-'+mode,['-DWF_'+k+'=1' for k in flags(scene,mode)+['DI_COUNT']])
    elif op=='count':
        rows=[]
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'):
                for mode in variants:
                    x,_=m.g.f.g.run(api,scene,scene+'-count-'+mode,20)
                    light,shadow,cell=map(int,x.reshape(-1,3).sum(axis=0,dtype=np.float64))
                    assert light>=shadow>0
                    rows.append(dict(api=api,scene=scene,mode=mode,light=light,shadow=shadow,cell=cell))
                    print(rows[-1],flush=True)
                    (root/'counts.json').write_text(json.dumps(rows,indent=2)+'\n')
    elif op=='tails':
        for api in ('dx','vk'):
            def read(mode,spp):
                raw=(root/f'{api}-kitchen-kitchen-{mode}-{spp}.pfm').read_bytes()
                return np.frombuffer(raw.split(b'\n',3)[3],dtype='<f4').reshape(-1,3)
            ref=read('ref',32)
            base=np.mean((read('native',20)-ref)**2,axis=1,dtype=np.float64)
            for mode in variants:
                error=np.mean((read(mode,20)-ref)**2,axis=1,dtype=np.float64)
                delta=error-base
                largest=np.partition(delta,-100)[-100:]
                print(f'|{api}|{mode}|{delta.mean():.7f}|{largest.sum()/len(error):.7f}|{delta.max():.4f}|')
    elif op=='totals':
        rows=json.loads((root/'counts.json').read_text())
        assert len(rows)==4*len(variants)
        for r in rows:
            ref=next(item for item in rows if item['api']==r['api'] and item['scene']==r['scene'] and item['mode']=='native')
            total=r['light']+r['cell']
            reduction=100*(1-total/(ref['light']+ref['cell']))
            saved=100*(1-r['shadow']/ref['shadow'])
            print(f"|{r['api']} {r['scene']}|{r['mode']}|{r['light']}|{r['cell']}|{reduction:.2f}%|{r['shadow']}|{saved:.2f}%|")
    elif op=='render':
        api,scene,mode=sys.argv[2:5]
        if api not in ('dx','vk') or scene not in ('dynamic','kitchen') or mode not in variants:
            raise ValueError('expected dx|vk dynamic|kitchen followed by a compiled mode')
        _,r=m.run(api,scene,mode)
        rows=json.loads((root/f'{api}-{scene}.json').read_text())['rows']
        assert [a['sha'] for a in rows if a['mode']==mode]==[r['sha']]*2
        print(mode,r['ms'],r['mib'])
    elif op=='report':
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'):
                m.choose(json.loads((root/f'{api}-{scene}.json').read_text())['rows'])
    else: raise ValueError(op)
