"""Run from repo root with vk or dxr. Requires material_order fixtures."""
import json, os, re, subprocess, sys
from pathlib import Path
import numpy as np
import material_order as m
import dxr_resident as bench
from live_temporal import command, update

root=m.root=Path('out/nile-all')
root.mkdir(exist_ok=True)
modes=['base','nile','tail','nileguard']


def vulkan(label,image,name,spp,seed,frames=18):
    moving=label!='kitchen'
    scene=m.fixture(label)
    spv=image.with_suffix('.spv')
    flags=['-DRT_TRIANGLE_QUERY=1',f'-DRT_AREA_TEST_SEED={seed}',f'-DRT_WALK_TEST_SEED={seed}']
    if moving:
        flags.append('-DRT_TWO_POSES=1')
    if name.startswith('ray'):
        if name in ('raylocal','rayboth'):
            flags.append('-DRT_ROOM_STRIP=8')
        if name in ('raypack','rayboth'):
            flags.append('-DRT_RAY_PACK=1')
        if name in ('raystage','rayboth'):
            flags.append('-DRT_RAY_STAGE=1')
        name='nilepair' if label=='kitchen' else 'nile'
    if name.startswith('nile'):
        flags.append('-DRT_NILE_ALL=1')
    if name in ('nilefast','nilelight'):
        flags.append('-DRT_NILE_FAST=1')
    if name=='nilelight':
        flags+=['-DRT_INDIRECT_TAIL=1','-DRT_LIGHT_SHOULDER=1']
    if name in ('nilepair','nileprotect','nilefast','nilelight'):
        flags.append('-DRT_NILE_PAIR=1')
    if name=='nileprotect':
        flags.append('-DRT_KEEP_BRIGHT=1')
    if name in ('tail','nileguard','nileprotect'):
        flags.append('-DRT_INDIRECT_TAIL=1')
    subprocess.run(['glslangValidator','-V','--target-env','vulkan1.2','-S','comp',*flags,
                    'shaders/nri_hybrid_direct_shadow.comp','-o',spv],check=True)
    cmd=command('vulkan',Path('build-hybrid-preview-vulkan'),scene.parent,image,'--interactive')
    cmd[1],cmd[7]=scene,spv
    for flag in ('--area-samples','--indirect-samples'):
        cmd[cmd.index(flag)+1]=str(spp)
    cmd+=['--triangle-queries','--direct-mode','full-ray','--mis','--ray-only']
    if moving:
        cmd+=['--pose-triangles','16384']
    log=image.with_suffix('.log')
    with log.open('w') as err, subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=err,text=True,env=dict(os.environ,RT_STUDIO_STAGES='1')) as p:
        try:
            update(p)
            times=[update(p,'trace 0 0 0')[0] for _ in range(frames if spp==2 else 0)]
            pixels=[]
            for _ in range(2 if moving else 1):
                update(p,'view 0 0 0')
                pixels.append(bench.read_pfm(image))
        finally:
            p.stdin.close()
            p.wait(timeout=30)
    if moving:
        assert np.any(pixels[0]!=pixels[1])
    peak=max(map(int,re.findall(r'studio_budget=complete local=(\d+)',log.read_text())))
    return np.stack(pixels),times[2:],peak


def dxr(label,image,name,spp,seed,frames=16):
    kitchen=label=='kitchen'
    scene=Path('out/interiors/kitchen/kitchen.rt' if kitchen else f'out/dxr-combo/{label}.rt')
    flags=['--clas-triangles'] if kitchen else ['--sphere-grid','128','64','--move-spheres','0.00390625']
    if name!='base':
        flags.append('--clas-'+name)
    run=subprocess.run([bench.exe,scene,image,str(spp),str(seed),'4','--wave-stats',*flags,
                        '--clas-frames',str(frames) if spp==2 else '2'],
                       env=dict(os.environ,RT_STUDIO_TIMING='1'),capture_output=True,timeout=180)
    if run.returncode:
        raise RuntimeError(run.stderr[-900:])
    data=json.loads(Path(str(image)+'.json').read_text())
    times=np.add(data['resident_ms'],data['clas_update_ms'])
    peak=max(map(int,re.findall(rb'studio_budget=\w+ local=(\d+)',run.stderr)))
    return bench.read_pfm(image)[None],times[2:],peak


def compare(x,y):
    assert x.shape==y.shape and np.isfinite(x).all() and x.max()>0
    e=np.mean(np.square(x-y,dtype=np.float64),axis=-1).ravel()
    n=int(.999*len(e))
    l=np.array([.2126,.7152,.0722],np.float32)
    a,b=x@l,y@l
    hot=b>=np.quantile(b,.99)
    return dict(mse=float(e.mean()),trim=float(np.partition(e,n)[:n].mean()),
                mae=float(np.abs(x-y).mean()),peak=float(a.max()),
                bright_bias=float((a-b)[hot].mean()),bias=float((a-b).mean()))


def measure(api, repeat=False):
    run={'vk':vulkan,'dxr':dxr}[api]
    rows=[]
    for label in (('dynamic','tiled') if repeat else ('kitchen','dynamic','tiled')):
        ref=run(label,root/f'{api}-{label}-ref.pfm','base',64,743)[0]
        for i,seed in enumerate([42,87173]):
            for name in (reversed(modes) if i else modes):
                image=root/f'{api}-{label}-{seed}-{name}.pfm'
                x,t,peak=run(label,image,name,2,seed)
                row=dict(scene=label,mode=name,seed=seed,size=list(x.shape),ms=float(np.median(t)),
                         p95=float(np.percentile(t,95)),mib=peak/2**20,**compare(x,ref))
                print(row,flush=True)
                rows.append(row)
                (root/f'{api}{"-repeat" if repeat else ""}.json').write_text(json.dumps(rows,indent=2)+'\n')


def changes():
    # Compare paired saved beauty images, independently of the noisy reference.
    for api in ('vk','dxr'):
        for seed in (42,87173):
            def read(mode):
                return bench.read_pfm(root/f'{api}-kitchen-{seed}-{mode}.pfm')
            for a,b in [('base','tail'),('nile','nileguard')]:
                before,after=read(a),read(b)
                y=before@np.array([.2126,.7152,.0722])
                changed=np.any(before!=after,axis=-1)
                yield dict(api=api,seed=seed,mode=b,changed=int(changed.sum()),
                           reduced=int(np.any(after<before,axis=-1).sum()),
                           increased=int(np.any(after>before,axis=-1).sum()),
                           peak_changed=bool(changed.ravel()[y.argmax()]))


def select(data,api,label):
    # Strict presets exclude biased compression. Require a second timing run.
    for key in (api,api+'-repeat'):
        for seed in (42,87173):
            pair={r['mode']:r for r in data.get(key,[]) if r['scene']==label and r['seed']==seed}
            if not {'base','nile'}<=pair.keys():
                return 'base'
            a,b=pair['base'],pair['nile']
            if not (b['ms']<a['ms'] and b['p95']<=1.05*a['p95'] and
                    b['mse']<a['mse'] and b['trim']<a['trim']):
                return 'base'
    return 'nile'


if __name__=='__main__':
    if sys.argv[1]=='report':
        data={api:json.loads((root/f'{api}.json').read_text()) for api in ('dxr','vk')}
        assert all(len(rows)==24 for rows in data.values())
        data['dxr-repeat']=json.loads((root/'dxr-repeat.json').read_text())
        assert len(data['dxr-repeat'])==16
        data['pairs']=list(changes())
        data['presets']={api:{scene:select(data,api,scene) for scene in ('kitchen','dynamic','tiled')}
                         for api in ('dxr','vk')}
        Path('docs/measurements/nile-transport.json').write_text(json.dumps(data,indent=2)+'\n')
    elif sys.argv[1]=='selected':
        results=json.loads(Path('docs/measurements/nile-transport.json').read_text())
        for api,run in [('dxr',dxr),('vk',vulkan)]:
            for scene,name in results['presets'][api].items():
                if name!='base':
                    x,t,_=run(scene,root/f'{api}-{scene}-selected.pfm',name,2,42)
                    expected=bench.read_pfm(root/f'{api}-{scene}-42-{name}.pfm')
                    assert np.array_equal(x[-1],expected)
                    print(api,scene,name,np.median(t))
    else:
        measure(sys.argv[1], '--repeat' in sys.argv)
