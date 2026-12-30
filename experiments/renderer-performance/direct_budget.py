"""Compare final-bounce next-event estimation policies in resident batches."""
import shadow_motion as m
import json, sys
from pathlib import Path
import numpy as np
guarded=['DI_RR','DI_GUARD']
pair=guarded+['DI_RES','DI_PAIR']
studies={
    'budget':{'native':[], 'reuse':['DI_RES'], 'budget':['DI_RR'], 'both':['DI_RES','DI_RR']},
    'guard':{'native':[], 'guard':guarded+['DI_RES']},
    'flux':{'native':[], 'guard':guarded+['DI_RES'], 'proxy':guarded+['DI_FLUX'],
            'combined':guarded+['DI_RES','DI_FLUX']},
    'pair':{'native':[], 'pair':pair},
    'retry':{'native':[], 'limited':['DI_TAIL'],
             'one':['DI_TAIL','DI_RETRY=1'],'two':['DI_TAIL','DI_RETRY=2']},
    'tail':{'native':[], 'limited':['DI_TAIL'], 'protected':pair+['DI_TAIL']},
}
options=[arg[2:] for arg in sys.argv if arg.startswith('--')]
if len(options)>1 or any(opt not in studies for opt in options):
    raise ValueError('Specify one study: '+', '.join(studies))
study=options[0] if options else 'budget'
variants=studies[study]
root=m.root=m.g.root=m.g.f.g.root=Path('out')/('direct-'+study)
root.mkdir(exist_ok=True)

def flags(scene,mode):
    if mode=='ref': return []
    return ['FRAME_PAIR','GRID','FREQUENCY','WEIGHTED']+(['MOVING_SHADE'] if scene=='dynamic' else [])+variants[mode]
m.flags=flags
m.modes=lambda scene:list(variants)
if __name__=='__main__':
    op=sys.argv[1]
    if study=='retry' and op in ('build-count','count','totals'):
        raise ValueError('Use build-mask and mask for --retry')
    if op=='build-holdout' and study=='retry':
        for scene in ('dynamic','kitchen'):
            keys=['-DWF_DI_HOLDOUT=1']
            if scene=='dynamic': keys.append('-DWF_MOVING_SHADE=1')
            m.g.f.g.build(scene+'-holdout',keys)
    elif op=='holdout' and study=='retry':
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'):
                m.g.f.g.run(api,scene,scene+'-holdout',32)
    elif op=='validate' and study=='retry':
        rows=[]
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'):
                def read(mode,spp):
                    data=(root/f'{api}-{scene}-{scene}-{mode}-{spp}.pfm').read_bytes()
                    return np.frombuffer(data.split(b'\n',3)[3],dtype='<f4').reshape(-1,3)
                def luma(rgb): return rgb @ np.array([.2126,.7152,.0722])
                ref=read('holdout',32)
                y=luma(ref)
                other=luma(read('ref',32))
                # Independent camera and BSDF dimensions, not two copies of a noisy top-100.
                stable=(np.minimum(y,other)>4)&(np.abs(y-other)<.1*np.maximum(y,other))
                assert stable.any()
                for mode,passes in [('native',20),('limited',20),('one',30),('two',40)]:
                    rgb=read(mode,passes)
                    out=luma(rgb)
                    excess=np.maximum(out-y,0)
                    rows.append(dict(api=api,scene=scene,mode=mode,pixels=int(stable.sum()),
                        stableRatio=float(out[stable].sum()/y[stable].sum()),
                        stableMAE=float(np.mean(abs(out[stable]-y[stable]))),
                        mse=float(np.mean((rgb-ref)**2,dtype=np.float64)),
                        peak=float(excess.max()),top=float(np.partition(excess,-100)[-100:].mean())))
                    a=rows[-1]
                    print(f"|{api} {scene}|{mode}|{a['pixels']}|{a['stableRatio']:.6f}|{a['stableMAE']:.6f}|{a['mse']:.7f}|{a['peak']:.3f}|{a['top']:.3f}|")
        (root/'validation.json').write_text(json.dumps(rows,indent=2)+'\n')
    elif op=='build-mask' and study=='retry':
        for scene in ('dynamic','kitchen'):
            for mode in ('one','two'):
                keys=flags(scene,mode)+['DI_RETRY_AUDIT']
                m.g.f.g.build(scene+'-mask-'+mode,['-DWF_'+k+('' if '=' in k else '=1') for k in keys])
    elif op=='mask' and study=='retry':
        rows=[]
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'):
                for mode,extra in [('one',1),('two',2)]:
                    x,_=m.g.f.g.run(api,scene,scene+'-mask-'+mode,(2+extra)*10)
                    mark,count,valid=x.reshape(-1,3).T
                    assert np.all(valid==1) and np.all((mark==0)|(mark==1)) and np.all(count==extra*mark)
                    rows.append(dict(api=api,scene=scene,mode=mode,pixels=len(mark),
                                     selected=int(mark.sum()),extra=int(count.sum())))
                    print(rows[-1],flush=True)
                    (root/'mask.json').write_text(json.dumps(rows,indent=2)+'\n')
    elif op=='build':
        for scene in ('dynamic','kitchen'):
            for mode in ['ref']+list(variants):
                keys=flags(scene,mode) if mode!='ref' else (['MOVING_SHADE'] if scene=='dynamic' else [])
                m.g.f.g.build(scene+'-'+mode,['-DWF_'+k+('' if '=' in k else '=1') for k in keys])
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
    elif op=='highlights':
        rows=[]
        for scene in ('dynamic','kitchen'):
            for api in ('dx','vk'):
                def luminance(mode,spp):
                    data=(root/f'{api}-{scene}-{scene}-{mode}-{spp}.pfm').read_bytes()
                    rgb=np.frombuffer(data.split(b'\n',3)[3],dtype='<f4').reshape(-1,3)
                    return rgb @ np.array([.2126,.7152,.0722])
                ref=luminance('ref',32)
                hot=np.argpartition(ref,-100)[-100:]
                for mode in variants:
                    y=luminance(mode,{'one':30,'two':40}.get(mode,20))
                    bright=np.maximum(y-ref,0)
                    top=np.partition(bright,-100)[-100:]
                    rows.append(dict(api=api,scene=scene,mode=mode,top=float(top.mean()),
                                     peak=float(top.max()),hot=float(y[hot].mean()/ref[hot].mean()),
                                     mean=float(y.mean()/ref.mean())))
                    print(f'|{api} {scene}|{mode}|{np.mean(top):.6f}|{max(top):.6f}|{np.mean(y[hot])/np.mean(ref[hot]):.6f}|{np.mean(y)/np.mean(ref):.6f}|')
        (root/'highlights.json').write_text(json.dumps(rows,indent=2)+'\n')
    elif op=='tails':
        for api in ('dx','vk'):
            def read(mode,spp):
                raw=(root/f'{api}-kitchen-kitchen-{mode}-{spp}.pfm').read_bytes()
                return np.frombuffer(raw.split(b'\n',3)[3],dtype='<f4').reshape(-1,3)
            ref=read('ref',32)
            base=np.mean((read('native',20)-ref)**2,axis=1,dtype=np.float64)
            for mode in variants:
                error=np.mean((read(mode,{'one':30,'two':40}.get(mode,20))-ref)**2,axis=1,dtype=np.float64)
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
    elif op in ('render','selected'):
        api,scene=sys.argv[2:4]
        if op=='selected':
            if study not in ('pair','retry') or api not in ('dx','vk') or scene not in ('dynamic','kitchen'):
                raise ValueError('selected dx|vk dynamic|kitchen --pair|--retry')
            rows=json.loads((root/f'{api}-{scene}.json').read_text())['rows']
            highlights=json.loads((root/'highlights.json').read_text())
            h={r['mode']:r for r in highlights if r['api']==api and r['scene']==scene}
            candidate='one' if study=='retry' else 'pair'
            base,test=([r for r in rows if r['mode']==key] for key in ('native',candidate))
            assert len(base)==len(test)==2
            def p95(group): return np.percentile([r['frames'] for r in group],95)
            ok=(all(t['ms']<b['ms'] for t,b in zip(test,base)) and
                sum(t['ms'] for t in test)<.98*sum(b['ms'] for b in base) and
                p95(test)<=p95(base) and test[0]['mse']<=base[0]['mse'] and
                test[0]['mae']<=base[0]['mae']*1.0001 and
                h[candidate]['peak']<=h['native']['peak'] and h[candidate]['top']<=h['native']['top'])
            if study=='retry':
                def records(name):
                    return {r['mode']:r for r in json.loads((root/f'{name}.json').read_text())
                            if r['api']==api and r['scene']==scene}
                validation=records('validation')
                a,b=validation['native'],validation[candidate]
                ok=(ok and records('mask')[candidate]['selected']>0 and b['pixels']>0 and
                    b['mse']<=a['mse'] and b['peak']<=a['peak'] and b['top']<=a['top'] and
                    abs(b['stableRatio']-1)<=abs(a['stableRatio']-1)+.001 and
                    b['stableMAE']<=a['stableMAE']*1.001)
            mode=candidate if ok else 'native'
        else:
            mode=sys.argv[4]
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
