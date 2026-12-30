"""Resident pilot for shadow BVH8 and motion-compensated shadow history."""
import shadow_motion as m
from pathlib import Path
import sys, json, os
import numpy as np
m.root=m.g.root=m.g.f.g.root=Path('out/shadow-region')
m.root.mkdir(exist_ok=True)
original=m.flags

def flags(scene,mode):
    if mode=='region': return original(scene,'short')+['S8_REGION']
    if mode=='flow': return original(scene,'history')+['FLAG_FLOW']
    return original(scene,mode)

def modes(scene):
    return ['native','short','region']+(['history','reject','flow'] if scene=='dynamic' else [])

m.flags,m.modes=flags,modes
if __name__=='__main__':
    op=sys.argv[1]
    if op=='build-audit':
        for scene in ('dynamic','kitchen'):
            keys=flags(scene,'region')+['SHADOW_AUDIT']
            m.g.f.g.build(scene+'-audit',['-DWF_'+k+('' if '=' in k else '=1') for k in keys])
    elif op=='audit':
        os.environ['RT_SHADOW8']='f'
        os.environ.pop('RT_SHADOW_FILTER',None)
        rows=[]
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'):
                x,_=m.g.f.g.run(api,scene,scene+'-audit',20)
                total,tested,blocked=map(int,x.reshape(-1,3).sum(axis=0,dtype=np.float64))
                assert total>=tested>0 and tested>=blocked>=0
                rows.append(dict(api=api,scene=scene,total=total,tested=tested,blocked=blocked))
                print(rows[-1])
        (m.root/'audit.json').write_text(json.dumps(rows,indent=2)+'\n')
    elif op in ('report','selected'):
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'):
                if op=='selected' and [api,scene]!=sys.argv[2:4]: continue
                data=json.loads((m.root/f'{api}-{scene}.json').read_text())
                mode=m.choose(data['rows'])
                assert mode==data['selected']
                if op=='selected':
                    _,test=m.run(api,scene,mode)
                    assert test['sha']==data['verify']['sha']
                    print(mode,test['ms'])
    elif op=='build': m.build()
    elif op=='inclusive':
        # One retained log per mode. The selected mode is run once more by bench.
        import re
        rows=[]
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'):
                for mode in ('native','short','region'):
                    log=(m.root/f'{api}-{scene}-{scene}-{mode}-20.log').read_text()
                    times=list(map(float,re.search(r'studio_samples_ms=([0-9.,e+-]+)',log)[1].split(',')))
                    assert len(times)==20 and min(times)>0
                    rows.append(dict(api=api,scene=scene,mode=mode,times=times))
                    print(api,scene,mode,round(sum(times)/10,4))
        (m.root/'inclusive.json').write_text(json.dumps(rows,indent=2)+'\n')
    elif op=='bench':
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'): m.bench(api,scene)
    elif op=='region':
        for api in ('dx','vk'): m.motion_error(api,['native','history','reject','flow'])
    else: raise ValueError(op)
