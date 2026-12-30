"""Resident pilot for shadow BVH8 and motion-compensated shadow history."""
import shadow_motion as m
from pathlib import Path
import sys, json, os
import numpy as np
local='--local' in sys.argv
queued=local or '--queue' in sys.argv
study='local' if local else 'queue' if queued else 'region'
m.root=m.g.root=m.g.f.g.root=Path('out')/('shadow-'+study)
filters=['confidence','support','balance'] if local else ['flow','confidence','support']
m.root.mkdir(exist_ok=True)
original=m.flags

def flags(scene,mode):
    if mode=='combined':
        return list(dict.fromkeys(flags(scene,'local')+flags(scene,'balance')))
    if mode=='local': return flags(scene,'queue')+['S8_LOCAL']
    if mode=='balance': return flags(scene,'support')+['FLAG_BALANCE']
    if mode=='queue': return flags(scene,'region')+['S8_QUEUE']
    if mode=='support': return flags(scene,'flow')+['FLAG_SUPPORT']
    if mode=='confidence': return flags(scene,'flow')+['FLAG_CONFIDENCE']
    if mode=='region': return original(scene,'short')+['S8_REGION']
    if mode=='flow': return original(scene,'history')+['FLAG_FLOW']
    return original(scene,mode)

def modes(scene):
    if local: return ['native','short','queue','local']+(['confidence','support','balance'] if scene=='dynamic' else [])
    if queued: return ['native','short','region','queue']+(['flow','confidence'] if scene=='dynamic' else [])
    return ['native','short','region']+(['history','reject','flow'] if scene=='dynamic' else [])

m.flags,m.modes=flags,modes
if __name__=='__main__':
    op=sys.argv[1]
    if op=='build-combined' and local:
        keys=flags('dynamic','combined')
        m.g.f.g.build('dynamic-combined',['-DWF_'+k+('' if '=' in k else '=1') for k in keys])
    elif op=='combined' and local:
        for api in ('dx','vk'):
            m.modes=lambda scene:['native','balance','combined']
            path=m.root/f'{api}-combined.json'
            m.bench(api,'dynamic',path)
            rows=json.loads(path.read_text())['rows']
            assert len({r['sha'] for r in rows if r['mode']!='native'})==1
    elif op=='build-support' and queued and not local:
        m.g.f.g.build('dynamic-support',['-DWF_'+k+'=1' for k in flags('dynamic','support')])
    elif op=='support' and queued and not local:
        for api in ('dx','vk'):
            m.modes=lambda scene:['native','flow','support']
            # Keep the original queue measurements alongside this second run.
            m.bench(api,'dynamic',m.root/f'{api}-support.json')
            m.motion_error(api,['native','flow','confidence','support'])
    elif op=='quality' and queued:
        api,objective=sys.argv[2:4]
        if api not in ('dx','vk') or objective not in ('lag','mse'):
            raise ValueError('quality dx|vk lag|mse --queue')
        change=json.loads((m.root/f'{api}-change.json').read_text())
        mode=min(filters,key=lambda k:change[k][objective])
        table='support' if mode=='support' and not local else 'dynamic'
        rows=json.loads((m.root/f'{api}-{table}.json').read_text())['rows']
        _,test=m.run(api,'dynamic',mode)
        assert [r['sha'] for r in rows if r['mode']==mode]==[test['sha']]*2
        print(api,objective,mode,test['ms'])
    elif op=='build-audit':
        for scene in ('dynamic','kitchen'):
            keys=flags(scene,study)+['SHADOW_AUDIT']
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
                for mode in modes(scene):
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
        for api in ('dx','vk'): m.motion_error(api,['native']+filters if local else ['native','flow','confidence'] if queued else ['native','history','reject','flow'])
    else: raise ValueError(op)
