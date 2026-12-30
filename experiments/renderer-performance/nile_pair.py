"""Paired NILE experiment. Run vk then dxr, with the nile_transport fixtures."""
from pathlib import Path
import json
import sys
import numpy as np
import nile_transport as nt


def measure(api,fast=False):
    root=nt.root=nt.m.root=Path('out/nile-fast' if fast else 'out/nile-pair')
    root.mkdir(exist_ok=True)
    render={'vk':nt.vulkan,'dxr':nt.dxr}[api]
    rows=[]
    for label in ('kitchen','dynamic','tiled'):
        ref=render(label,root/f'{api}-{label}-ref.pfm','base',64,743)[0]
        weights=np.array([.2126,.7152,.0722])
        y=ref@weights
        hot=y>=np.quantile(y,.99)
        modes=['base','nile','nilepair','nileguard','nileprotect']
        if fast:
            modes=['nile','nilepair','nilefast','nileprotect','nilelight']
        for phase,seed in enumerate([42,87173]):
            images={}
            for name in (reversed(modes) if phase else modes):
                image=root/f'{api}-{label}-{seed}-{name}.pfm'
                x,t,peak=render(label,image,name,2,seed,66 if api=="vk" else 32)
                images[name]=x
                row=dict(scene=label,mode=name,seed=seed,ms=float(np.median(t)),
                         p95=float(np.percentile(t,95)),mib=peak/2**20,
                         bright_mae=float(np.abs((x@weights-y)[hot]).mean()),**nt.compare(x,ref))
                if api=='dxr':
                    data=json.loads(Path(str(image)+'.json').read_text())
                    row.update({k:data[k] for k in ('shadow_rays','bounce_rays')})
                print(row,flush=True)
                rows.append(row)
            if fast:
                assert np.array_equal(images['nilefast'],images['nile'])
            assert np.array_equal(images['nilepair'],images['nile'])
            for row in rows[-len(modes):]:
                delta=np.any(images[row['mode']]!=images['nile'],axis=-1)
                row.update(changed=int(delta.sum()),hot_changed=int(delta[hot].sum()))
            (root/f'{api}.json').write_text(json.dumps(rows,indent=2)+'\n')



def highlights(api,fast=False):
    root=Path('out/nile-fast' if fast else 'out/nile-pair')
    render={'vk':nt.vulkan,'dxr':nt.dxr}[api]
    weights=np.array([.2126,.7152,.0722])
    def read(suffix):
        return nt.bench.read_pfm(root/f'{api}-kitchen-{suffix}.pfm')@weights
    a=read('ref')
    b=render('kitchen',root/f'{api}-kitchen-alt.pfm','base',64,93011)[0][0]@weights
    # Stable bright pixels excluding the large constant emitter plateau.
    y=(a+b)*.5
    mask=(np.minimum(a,b)>1)&(np.abs(a-b)<.15*y)&(np.abs(y-16.032)>.01)
    rows=[]
    for seed in (42,87173):
        orig=read(f'{seed}-nile')
        for mode in (('nile','nileprotect','nilelight') if fast else ('nile','nileguard','nileprotect')):
            x=read(f'{seed}-{mode}')
            d=(x-y)[mask]
            rows.append(dict(seed=seed,mode=mode,stable=int(mask.sum()),
                             altered=int(((x!=orig)&mask).sum()),
                             darkened_below_ref=int(((x<orig)&(x<y)&mask).sum()),
                             mae=float(np.abs(d).mean()),bias=float(d.mean())))
    print(api,rows,flush=True)
    (root/f'{api}-hot.json').write_text(json.dumps(rows,indent=2)+'\n')


def confirm(api):
    root=Path('out/nile-pair')
    render={'vk':nt.vulkan,'dxr':nt.dxr}[api]
    rows=[]
    for seed,order in [(42,['nilepair','nile']),(87173,['nile','nilepair'])]:
        expected=nt.bench.read_pfm(root/f'{api}-kitchen-{seed}-nile.pfm')
        for mode in order:
            x,t,_=render('kitchen',root/f'{api}-check.pfm',mode,2,seed,130 if api=='vk' else 32)
            assert np.array_equal(expected,x[0])
            rows.append(dict(mode=mode,seed=seed,ms=float(np.median(t)),
                             p95=float(np.percentile(t,95)),samples=list(t)))
            print(api,mode,seed,rows[-1]['ms'],rows[-1]['p95'],flush=True)
    (root/f'{api}-check.json').write_text(json.dumps(rows,indent=2)+'\n')


def report():
    root=Path('out/nile-pair')
    data={}
    for api in ('vk','dxr'):
        tests,hot,check=[json.loads((root/f'{api}{suffix}.json').read_text())
                         for suffix in ('','-hot','-check')]
        assert len(tests)==30 and len(check)==4
        # Select only within an already requested NILE run.
        passed=True
        for trial in ([r for r in tests if r['scene']=='kitchen'],check):
            for seed in (42,87173):
                pair={r['mode']:r for r in trial if r['seed']==seed}
                a,b=pair['nile'],pair['nilepair']
                passed &= b['ms']<a['ms'] and b['p95']<a['p95'] and not b.get('changed',0)
        data[api]=dict(kitchen_nile='nilepair' if passed else 'nile',
                       results=tests,highlights=hot,confirmation=check)
    Path('docs/measurements/nile-pair.json').write_text(json.dumps(data,indent=2)+'\n')


def check_dynamic():
    root=Path('out/nile-fast')
    rows=[]
    for seed,order in [(42,['nilepair','nile']),(87173,['nile','nilepair'])]:
        expected=nt.bench.read_pfm(root/f'dxr-dynamic-{seed}-nile.pfm')
        for mode in order:
            x,t,_=nt.dxr('dynamic',root/'dxr-repeat.pfm',mode,2,seed,32)
            assert np.array_equal(expected,x[0])
            rows.append(dict(mode=mode,seed=seed,ms=float(np.median(t)),
                             p95=float(np.percentile(t,95))))
    print(rows)
    (root/'dynamic-repeat.json').write_text(json.dumps(rows,indent=2)+'\n')


def fast_report():
    root=Path('out/nile-fast')
    data={}
    for api in ('dxr','vk'):
        rows=json.loads((root/f'{api}.json').read_text())
        hot=json.loads((root/f'{api}-hot.json').read_text())
        assert len(rows)==30 and len(hot)==6
        selection={}
        for scene in ('kitchen','dynamic','tiled'):
            current='nilepair' if api=='vk' and scene=='kitchen' else 'nile'
            passed=True
            for seed in (42,87173):
                pair={r['mode']:r for r in rows if r['scene']==scene and r['seed']==seed}
                a,b=pair[current],pair['nilefast']
                passed &= (b['changed']==0 and b['ms']<a['ms'] and b['p95']<a['p95'])
            selection[scene]='nilefast' if passed else current
        data[api]=dict(nile_presets=selection,results=rows,highlights=hot)
    data['dxr']['dynamic_repeat']=json.loads((root/'dynamic-repeat.json').read_text())
    # Optional biased preview, never used for the exact NILE preset.
    data['vk']['kitchen_highlight_preview']='nilelight'
    Path('docs/measurements/nile-fast.json').write_text(json.dumps(data,indent=2)+'\n')


if __name__=='__main__':
    if sys.argv[1]=='preview':
        root=Path('out/nile-fast')
        mode=json.loads(Path('docs/measurements/nile-fast.json').read_text())['vk']['kitchen_highlight_preview']
        x,t,_=nt.vulkan('kitchen',root/'preview.pfm',mode,2,42,66)
        assert np.array_equal(x[0],nt.bench.read_pfm(root/f'vk-kitchen-42-{mode}.pfm'))
        print(mode,np.median(t),np.percentile(t,95))
    elif sys.argv[1]=='check-dynamic':
        check_dynamic()
    elif sys.argv[1]=='fast-report':
        fast_report()
    elif sys.argv[1]=='fast':
        for backend in ('dxr','vk'):
            measure(backend,True)
            highlights(backend,True)
    elif sys.argv[1]=='selected':
        api=sys.argv[2]
        root=Path('out/nile-pair')
        mode=json.loads(Path('docs/measurements/nile-pair.json').read_text())[api]['kitchen_nile']
        render={'vk':nt.vulkan,'dxr':nt.dxr}[api]
        pixels,t,_=render('kitchen',root/f'{api}-selected.pfm',mode,2,42,66 if api=='vk' else 32)
        assert np.array_equal(pixels[0],nt.bench.read_pfm(root/f'{api}-kitchen-42-nile.pfm'))
        print(api,mode,np.median(t),np.percentile(t,95))
    elif sys.argv[1]=='report':
        report()
    elif sys.argv[1]=='confirm':
        for api in ('dxr','vk'):
            confirm(api)
    elif sys.argv[1]=='highlights':
        for api in ('vk','dxr'):
            highlights(api)
    else:
        measure(sys.argv[1])
