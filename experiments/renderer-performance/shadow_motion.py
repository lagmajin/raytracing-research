"""Measure and select resident shadow paths using paired observations."""
import shadow_grid as g
import numpy as np
import json, sys
from pathlib import Path
root=g.root=g.f.g.root=Path('out/shadow-motion')
root.mkdir(exist_ok=True)
def modes(scene):
    return ['native','float','fast','short']+(['history','reject'] if scene=='dynamic' else [])
def flags(scene,mode):
    keys=['FRAME_PAIR']
    if scene=='dynamic': keys+=['MOVING_SHADE']
    else: keys+=['GRID','FREQUENCY','WEIGHTED']
    if mode in ('float','fast','short'): keys+=['SHADOW8']
    if mode in ('fast','short'): keys+=['S8_FAST']
    if mode=='short': keys+=['S8_LIMIT=2']
    if mode in ('history','reject'): keys+=['SHADOW_FILTER']
    if mode=='reject': keys+=['FLAG_REJECT']
    return keys
def build():
    g.f.g.build('previous',['-DWF_MOVING_SHADE=1','-DWF_FLAG_PREVIOUS=1'])
    for scene in ('dynamic','kitchen'):
        for mode in ['ref']+modes(scene):
            keys=flags(scene,mode) if mode!='ref' else (['MOVING_SHADE'] if scene=='dynamic' else [])
            g.f.g.build(scene+'-'+mode,['-DWF_'+k+('' if '=' in k else '=1') for k in keys])
if __name__=='__main__' and sys.argv[1]=='build': build()

def run(api,scene,mode):
    import os
    for k in ('RT_SHADOW8','RT_SHADOW_FILTER'): os.environ.pop(k,None)
    keys=flags(scene,mode)
    if 'SHADOW8' in keys: os.environ['RT_SHADOW8']='f'
    if 'SHADOW_FILTER' in keys: os.environ['RT_SHADOW_FILTER']='1'
    if 'DI_QUEUE' in keys: os.environ['RT_DI_QUEUE']='1'
    else: os.environ.pop('RT_DI_QUEUE',None)
    name=scene+'-'+mode
    passes=2+sum(int(k.split('=')[1]) for k in keys if k.startswith('DI_RETRY='))
    x,r=g.f.g.run(api,scene,name,32 if mode=='ref' else passes*10)
    if 'SHADOW8' in keys:
        assert 'shadow8_bytes=4036' in (root/f'{api}-{scene}-{name}-20.log').read_text()
    r['mode']=mode
    if mode!='ref':
        frames=np.array(r.pop('times')).reshape(-1,passes).sum(axis=1)[2:]
        assert len(frames)==8 and np.all(frames>0)
        r.update(ms=float(np.median(frames)),frames=frames.tolist())
    return x,r

def choose(rows):
    groups={m:[r for r in rows if r['mode']==m] for m in dict.fromkeys(r['mode'] for r in rows)}
    base=groups['native']
    assert len(base)==2
    def stats(a):
        return np.mean([r['ms'] for r in a]),np.percentile([r['frames'] for r in a],95)
    eligible=['native']
    for m,a in groups.items():
        assert len(a)==2 and a[0]['sha']==a[1]['sha']
        ms,p95=stats(a)
        same=a[0]['sha']==base[0]['sha']
        print(f"|{a[0]['api']} {a[0]['scene']}|{m}|{ms:.4f}|{p95:.4f}|{a[0]['mse']:.7f}|{a[0]['mae']:.6f}|{np.mean([r['mib'] for r in a]):.2f}|{same}|")
        if same and all(x['ms']<y['ms'] for x,y in zip(a,base)) and ms<.98*stats(base)[0] and p95<=stats(base)[1]:
            eligible.append(m)
    return min(eligible,key=lambda m:stats(groups[m])[0])

def bench(api,scene,output=None):
    ref,_=run(api,scene,'ref')
    rows=[]
    for order in (modes(scene),modes(scene)[::-1]):
        for mode in order:
            x,r=run(api,scene,mode)
            r.update(mse=float(np.mean((x-ref)**2,dtype=np.float64)),mae=float(np.mean(abs(x-ref),dtype=np.float64)))
            rows.append(r)
            print(api,scene,mode,r['ms'],r['sha'][:8],flush=True)
    selected=choose(rows)
    _,test=run(api,scene,selected)
    assert test['sha']==rows[0]['sha']
    (output or root/f'{api}-{scene}.json').write_text(json.dumps(dict(rows=rows,selected=selected,verify=test),indent=2)+'\n')

def motion_error(api,variants=('native','history','reject')):
    previous,_=g.f.g.run(api,'dynamic','previous',32)
    def read(mode,spp):
        data=(root/f'{api}-dynamic-dynamic-{mode}-{spp}.pfm').read_bytes()
        return np.frombuffer(data.split(b'\n',3)[3],dtype='<f4').reshape(-1,3)
    ref=read('ref',32)
    change=ref-previous.reshape(-1,3)
    mask=np.max(abs(change),axis=1)>0.1
    assert 0<mask.sum()<len(mask)
    result={'pixels':int(mask.sum())}
    for mode in variants:
        delta=(read(mode,20)-ref)[mask].astype(np.float64)
        # Signed component of the residual toward the previous shadow.
        v=change[mask].astype(np.float64)
        result[mode]=dict(mse=float(np.mean(delta**2)),lag=float(-np.sum(delta*v)/np.sum(v*v)))
    print(api,result)
    (root/f'{api}-change.json').write_text(json.dumps(result,indent=2)+'\n')

if __name__=='__main__' and sys.argv[1]=='region':
    for api in ('dx','vk'): motion_error(api)
elif __name__=='__main__' and sys.argv[1]=='selected':
    api,scene=sys.argv[2:4]
    assert api in ('dx','vk') and scene in ('dynamic','kitchen')
    data=json.loads((root/f'{api}-{scene}.json').read_text())
    selected=choose(data['rows'])
    _,r=run(api,scene,selected)
    assert r['sha']==data['verify']['sha']
    print(selected,r['ms'])
elif __name__=='__main__' and sys.argv[1]!='build':
    for scene in ('dynamic','kitchen'):
        for api in ('dx','vk'):
            if sys.argv[1]=='bench': bench(api,scene)
            elif sys.argv[1]=='report':
                data=json.loads((root/f'{api}-{scene}.json').read_text())
                assert choose(data['rows'])==data['selected']
            else: raise ValueError(sys.argv[1])
