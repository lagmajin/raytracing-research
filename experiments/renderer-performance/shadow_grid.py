"""Compare auxiliary shadow BVH and temporal visibility reconstruction."""
import mass_grid as m
import os, json, re, sys
from pathlib import Path
import numpy as np
f=m.f
root=m.root=f.root=f.g.root=Path('out/shadow-grid')
root.mkdir(exist_ok=True)
variants={'plain':[], 'float':['SHADOW8'], 'quant':['SHADOW8'],
          'filter':['SHADOW_FILTER'],'qfilter':['SHADOW8','SHADOW_FILTER']}
extra={'plain':[], 'mom-filter':['SHADOW_FILTER','SHADOW_MOMENTS'],
       'filter':['SHADOW_FILTER'],'quant':['SHADOW8']}
def build():
    f.g.build('base')
    for prefix in ('','pan-'):
        for mode,flags in variants.items():
            keys=['FRAME_PAIR']+flags+(['PAN'] if prefix else [])
            f.g.build(prefix+mode,['-DWF_'+k+'=1' for k in keys])
def trial(api,scene,mode):
    for key in ('RT_SHADOW_FILTER','RT_SHADOW8'): os.environ.pop(key,None)
    if 'SHADOW8' in variants.get(mode,[]): os.environ['RT_SHADOW8']=mode[0]
    if 'filter' in mode: os.environ['RT_SHADOW_FILTER']='1'
    prefix='pan-' if scene=='moved' and mode!='base' else ''
    return f.g.run(api,scene,prefix+mode,32 if mode=='base' else 20)
def bench(api,suffix=''):
    rows=[]
    for scene in ('kitchen','moved'):
        ref,_=trial(api,scene,'base')
        for order in (list(variants),list(variants)[::-1]):
            for mode in order:
                x,r=trial(api,scene,mode)
                info=(root/f"{api}-{scene}-{r['mode']}-20.log").read_text()
                frames=np.array(r.pop('times')).reshape(-1,2).sum(axis=1)
                record=re.search(r'shadow8_bytes=(\d+) build_ms=([\d.]+)',info)
                if 'SHADOW8' in variants[mode]: assert record
                r.update(mode=mode,frames=frames.tolist(),ms=float(np.median(frames[2:])),
                         mse=float(np.mean((x-ref)**2,dtype=np.float64)),
                         mae=float(np.mean(abs(x-ref),dtype=np.float64)),
                         build=float(record[2]) if record else 0,bytes=int(record[1]) if record else 0)
                rows.append(r)
                print(scene,mode,r['ms'],r['mib'],r['mse'],r['sha'][:8],flush=True)
                (root/(api+suffix+'.json')).write_text(json.dumps(rows,indent=2)+'\n')
def integrated(api):
    rows=[]
    for scene in ('kitchen','moved'):
        modes=['previous','temporal-filter']
        if scene=='kitchen': modes+=['float-previous']
        for order in (modes,modes[::-1]):
            for mode in order:
                variants[mode]=['SHADOW8'] if mode=='float-previous' else []
                # Moved version has different sampling controls on each API.
                key=mode if scene=='kitchen' else api+'-'+mode
                variants[key]=variants[mode]
                x,r=trial(api,scene,key)
                ref=np.frombuffer((root/f'{api}-{scene}-base-32.pfm').read_bytes().split(b'\n',3)[3],dtype='<f4')
                ts=np.array(r.pop('times')).reshape(-1,2).sum(axis=1)
                r.update(mode=mode,ms=float(np.median(ts[2:])),frames=ts.tolist(),
                         mse=float(np.mean((x-ref)**2,dtype=np.float64)),
                         mae=float(np.mean(abs(x-ref),dtype=np.float64)))
                print(api,scene,mode,r['ms'],r['mse'],r['mib'],r['sha'][:8],flush=True)
                rows.append(r)
                (root/(api+'-integrated.json')).write_text(json.dumps(rows,indent=2)+'\n')
def report(suffix):
    for api in ('dx','vk'):
        rows=json.loads((root/(api+suffix+'.json')).read_text())
        for scene in ('kitchen','moved'):
            data=[r for r in rows if r['scene']==scene]
            families=[('plain','float','quant'),('filter','qfilter')]
            modes=extra if suffix else variants
            if suffix=='-integrated':
                families=[('previous','float-previous')]
                modes=['previous','temporal-filter']+(['float-previous'] if scene=='kitchen' else [])
            for family in families:
                assert len({r['sha'] for r in data if r['mode'] in family})==1
            for mode in modes:
                a=[r for r in data if r['mode']==mode]
                assert len(a)==2 and a[0]['sha']==a[1]['sha']
                def mean(k): return np.mean([r[k] for r in a])
                ts=np.array([r['frames'][2:] for r in a])
                assert ts.shape==(2,8) and np.all(ts>0)
                build='-' if suffix=='-integrated' else format(mean('build'),'.3f')
                print(f"|{api} {scene}|{mode}|{mean('ms'):.4f}|{np.percentile(ts,95):.4f}|{mean('mse'):.7f}|{mean('mae'):.6f}|{mean('mib'):.2f}|{build}|")
if __name__=='__main__':
    op=sys.argv[1]
    if op=='selected':
        api,scene=sys.argv[2:4]
        assert api in ('dx','vk') and scene in ('kitchen','moved')
        mode='previous'
        if (api,scene)==('vk','kitchen'):
            mode='temporal-filter' if '--quality' in sys.argv else 'float-previous'
        key=mode if scene=='kitchen' else api+'-'+mode
        variants[key]=['SHADOW8'] if mode=='float-previous' else []
        _,r=trial(api,scene,key)
        rows=json.loads((root/(api+'-integrated.json')).read_text())
        assert [a['sha'] for a in rows if a['scene']==scene and a['mode']==mode]==[r['sha']]*2
        print(api,scene,mode,np.median(np.array(r['times']).reshape(-1,2).sum(axis=1)[2:]),r['sha'])
    elif op=='report': report(sys.argv[2] if len(sys.argv)>2 else '')
    elif op=='integrated': integrated(sys.argv[2])
    elif op=='build-integrated':
        for prefix,base in [('',['GRID','FREQUENCY','WEIGHTED']),('pan-dx-',['PAN']),('pan-vk-',['PAN','AREA_RANK'])]:
            for mode,flags in [('previous',[]),('temporal-filter',['SHADOW_FILTER']),('float-previous',['SHADOW8'])]:
                if prefix and mode=='float-previous': continue
                f.g.build(prefix+mode,['-DWF_'+k+'=1' for k in ['FRAME_PAIR']+base+flags])
    elif op=='build-audit':
        for prefix in ('','pan-'):
            flags=['-DWF_FRAME_PAIR=1','-DWF_SHADOW8=1','-DWF_SHADOW_AUDIT=1']
            if prefix: flags.append('-DWF_PAN=1')
            f.g.build(prefix+'audit',flags)
    elif op=='audit':
        results=[]
        for api in ('dx','vk'):
            for scene in ('kitchen','moved'):
                os.environ.pop('RT_SHADOW_FILTER',None)
                os.environ['RT_SHADOW8']='q'
                x,_=f.g.run(api,scene,('pan-' if scene=='moved' else '')+'audit',20)
                total,blocked,wrong=map(int,x.reshape(-1,3).sum(axis=0,dtype=np.float64))
                print(api,scene,total,blocked,wrong,flush=True)
                assert total>0 and wrong==0
                results.append(dict(api=api,scene=scene,total=total,blocked=blocked,wrong=wrong))
        (root/'audit.json').write_text(json.dumps(results,indent=2)+'\n')
    elif op=='extra':
        for prefix in ('','pan-'):
            flags=['-DWF_FRAME_PAIR=1','-DWF_SHADOW_FILTER=1','-DWF_SHADOW_MOMENTS=1']
            if prefix: flags.append('-DWF_PAN=1')
            f.g.build(prefix+'mom-filter',flags)
    elif op=='check':
        variants=extra
        bench(sys.argv[2],'-check')
    elif op=='build': build()
    else: bench(op)
