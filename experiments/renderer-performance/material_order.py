"""Resident DXR/Vulkan comparisons. Pick one of --cross, --srdh, --packets, --glass
or omit all switches for material ordering. Optionally restrict to --dxr or --vk.
--packets --vk --hot-cuts tests 16 area draws. Add --whole-wave to --packets
for the second blocker and (without --hot-cuts) subgroup texture experiments.
"""
import json, os, re, subprocess, sys
from pathlib import Path
import numpy as np
import dxr_resident as bench

cross='--cross' in sys.argv
srdh='--srdh' in sys.argv
glass='--glass' in sys.argv
packets='--packets' in sys.argv
full='--whole-wave' in sys.argv
cuts='--hot-cuts' in sys.argv
if full and not packets:
    raise SystemExit('--whole-wave requires --packets')
if cuts and ('--vk' not in sys.argv or not packets):
    raise SystemExit('--hot-cuts requires --packets --vk')
variants={'base':[], 'collab':['-DRT_COLLAB=1'], 'recent':['-DRT_SRDH=1'],
          'penumbra':['-DRT_SRDH=1','-DRT_PENUMBRA=1'], 'srdh':['-DRT_SRDH=2'],
          'ranked':['-DRT_SRDH=2','-DRT_PENUMBRA=1'],
          'combined':['-DRT_SRDH=2','-DRT_PENUMBRA=1','-DRT_COLLAB=1']}
if cuts:
    variants={key:variants[key] for key in ('base','srdh')}
    variants['hot']=['-DRT_SRDH=2','-DRT_HOT_CUTS=1']
if full:
    variants={'base':[], 'srdh':['-DRT_SRDH=2'], 'dual':['-DRT_SRDH=2','-DRT_DUAL_FACE=1']}
    if cuts:
        variants['dual'].append('-DRT_HOT_CUTS=1')
        variants['srdh'].append('-DRT_HOT_CUTS=1')
    else:
        variants['wavefilter']=['-DRT_WAVE_FILTER=1']
if sum((cross,srdh,glass,packets))>1 or ('--dxr' in sys.argv and '--vk' in sys.argv):
    raise SystemExit(__doc__)
root=Path('out')/('hot-cuts' if cuts else 'packets' if packets else 'glass-fit' if glass else 'srdh' if srdh else
                  'cross-order' if cross else 'material-order')
if full:
    root=Path('out/dual-cuts' if cuts else 'out/whole-wave')
root.mkdir(exist_ok=True)
def dxr():
    bench.root=root
    rows=[]
    for label in ['dynamic','tiled','kitchen']:
        kitchen=label=='kitchen'
        scene=Path('out/interiors/kitchen/kitchen.rt' if kitchen else f'out/dxr-combo/{label}.rt')
        common=['--wave-stats']+(['--clas-triangles'] if kitchen else
                 ['--sphere-grid','128','64','--move-spheres','0.00390625'])
        ref=bench.read_pfm(Path(f'out/dxr-combo/{label}-clas.pfm'))
        modes={'base':[], 'direction':['--clas-order'], 'material':['--clas-material']}
        if cross:
            modes={'base':[], 'cross':['--clas-cross'], 'predict':['--clas-predict']}
        if srdh:
            modes={'base':[], 'recent':['--clas-recent'], 'srdh':['--clas-srdh']}
        if glass:
            modes={'base':[], 'glass':['--clas-glass-fit']}
        if packets:
            modes={name:[] if name=='base' else ['--clas-'+name] for name in variants}
        for i in range(3):
            for name in (reversed(modes) if i%2 else modes):
                row=bench.measure(scene,common,name,modes[name],i,ref)
                if srdh or packets:
                    row['shadow_rays']=json.loads((root/(scene.stem+'.pfm.json')).read_text())['shadow_rays']
                row.update(api='dxr',scene=label)
                rows.append(row)
                (root/'dxr.json').write_text(json.dumps(rows,indent=2)+'\n')

def fixture(label):
    if label=='kitchen':
        return Path('out/interiors/kitchen/kitchen.rt')
    scene=root/(label+'.rt')
    # Vulkan's surface probe only accepts triangle/quad records. Each grid
    # cell is a small square. Keep the fixed rows and two moving poses.
    with scene.open('w') as f:
        for line in Path(f'out/dxr-combo/{label}.rt').read_text().splitlines():
            if not line.startswith('sphere '):
                print(line,file=f)
        for first,dx in [(64,0),(0,0),(0,1/256)]:
            for y in range(first,first+64):
                for x in range(128):
                    u=((x+.5)/128-.5)*1.75+dx-5/1024
                    v=((y+.5)/128-.5)*1.75+1-5/1024
                    print(f'quad blue {u} {v} 0 0.009765625 0 0 0 0.009765625 0',file=f)
    return scene


def vulkan():
    from live_temporal import command,update
    build=Path('build-hybrid-preview-vulkan')
    rows=[]
    for label in ('dynamic','tiled','kitchen'):
        moving=label!='kitchen'
        scene=fixture(label)
        modes={'base':[], 'direction':['-DRT_ROOM_WAVE=1'], 'material':['-DRT_MATERIAL_ORDER=1']}
        if cross:
            modes={'base':[], 'cross':['-DRT_CROSS_TILE=1'], 'predict':['-DRT_CROSS_TILE=2']}
        if srdh:
            modes={'base':[], 'recent':['-DRT_SRDH=1'], 'srdh':['-DRT_SRDH=2']}
        if glass:
            modes={'base':[], 'glass':['-DRT_FRESNEL150=1']}
        if packets:
            modes=variants
        refs=[]
        for name,flags in modes.items():
            defines=['-DRT_TRIANGLE_QUERY=1']+flags+(['-DRT_TWO_POSES=1'] if moving else [])
            subprocess.run(['glslangValidator','-V','--target-env','vulkan1.2','-S','comp',*defines,
                'shaders/nri_hybrid_direct_shadow.comp','-o',root/(name+'.spv')],check=True)
        for i in range(3):
            for name in (reversed(modes) if i%2 else modes):
                image=root/f'vk-{label}-{name}.pfm'
                cmd=command('vulkan',build,scene.parent,image,'--interactive')
                cmd[1]=scene
                cmd[7]=root/(name+'.spv')
                for flag in ('--area-samples','--indirect-samples'):
                    cmd[cmd.index(flag)+1]='16' if cuts and flag=='--area-samples' else '2'
                cmd+=['--triangle-queries','--direct-mode','full-ray','--mis','--ray-only']
                if moving:
                    cmd+=['--pose-triangles','16384']
                log=image.with_suffix('.log')
                with log.open('w') as err, subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                        stderr=err,text=True,env=dict(os.environ,RT_STUDIO_STAGES='1',**({'RT_FILTER_PARTITION':'1'} if name=='wavefilter' else {}))) as p:
                    try:
                        update(p)
                        times=[update(p,'trace 0 0 0')[:2] for _ in range(18)]
                        pixels=[]
                        for _ in range(2 if moving else 1):
                            update(p,'view 0 0 0')
                            pixels.append(bench.read_pfm(image))
                    finally:
                        p.stdin.close()
                        p.wait(timeout=30)
                if not refs:
                    refs=pixels
                    if moving:
                        assert np.any(refs[0]!=refs[1])
                assert all(np.isfinite(x).all() and x.max()>0 for x in pixels)
                peak=max(map(int,re.findall(r'studio_budget=complete local=(\d+)',log.read_text())))
                draw,wall=np.array(times[2:]).T
                row=dict(api='vk',scene=label,mode=name,phase=i,draw=draw.tolist(),
                         median=float(np.median(draw)),p95=float(np.percentile(draw,95)),
                         wall_per_frame=float(np.mean(wall)),mib=peak/2**20,
                         changed=sum(int(np.any(x!=y,axis=2).sum()) for x,y in zip(pixels,refs)),
                         rmse=max(float(np.sqrt(np.mean((x-y)**2))) for x,y in zip(pixels,refs)))
                print(label,i,name,row['median'],row['changed'],row['mib'],flush=True)
                rows.append(row)
                (root/'vk.json').write_text(json.dumps(rows,indent=2)+'\n')


def paired():
    """Alternate Kitchen variants on the same device and resident acceleration structure."""
    from live_temporal import command,update
    image=root/'paired.pfm'
    cmd=command('vulkan',Path('build-hybrid-preview-vulkan'),Path('out/interiors/kitchen'),image,'--interactive')
    if full:
        names=['base','srdh','dual']
    elif cuts:
        names=['base','srdh','hot']
    elif packets or srdh:
        names=['base','recent','srdh']
    elif cross:
        names=['base','cross','predict']
    else:
        names=['base','direction','material']
    cmd[7]=root/'base.spv'
    for flag in ('--area-samples','--indirect-samples'):
        cmd[cmd.index(flag)+1]='16' if cuts and flag=='--area-samples' else '2'
    cmd+=['--triangle-queries','--direct-mode','full-ray','--mis','--ray-only',
          '--mis-shader',root/(names[1]+'.spv'),'--mis-shader',root/(names[2]+'.spv')]
    with (root/'paired.log').open('w') as log, subprocess.Popen(cmd,stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=log,text=True,env=dict(os.environ,RT_STUDIO_STAGES='1')) as p:
        try:
            update(p)
            samples=[[],[],[]]
            for slot in range(3):
                update(p,f'variant {slot} view 0 0 0')
                x=bench.read_pfm(image)
                if slot==0:
                    ref=x
                assert np.array_equal(ref,x)
            for i in range(24):
                for slot in ([0,1,2] if i%2==0 else [2,1,0]):
                    samples[slot].append(update(p,f'variant {slot} trace 0 0 0')[:2])
            # Only adopt a variant in the live session where it earned the win.
            def score(slot):
                gpu,wall=np.array(samples[slot]).T
                return np.array([np.median(gpu),np.percentile(gpu,95),np.median(wall)])
            scores=np.array([score(slot) for slot in range(3)])
            candidates=[slot for slot in (1,2) if
                        np.all(scores[slot]<scores[0]*[.97,1.10,1.03])]
            chosen=min(candidates,key=lambda k:scores[k,0],default=0)
            finalist=names[chosen]
            validation=[]
            for i in range(12):
                validation.append([update(p,f'variant {slot} trace 0 0 0')[:2]
                                   for slot in [0,chosen]])
            a,b=np.median(validation,axis=0)
            if b[0]>=.97*a[0] or b[1]>1.03*a[1]:
                chosen=0
            update(p,f'variant {chosen} view 0 0 0')
            assert np.array_equal(ref,bench.read_pfm(image))
            print('Kitchen selected',chosen,'validation',a,b,flush=True)
        finally:
            p.stdin.close()
            p.wait(timeout=30)
    (root/'paired.json').write_text(json.dumps(dict(samples=samples,validation=validation,finalist=finalist,selected=names[chosen]),indent=2)+'\n')
    print(np.median(samples,axis=1))


def confirm_recent():
    # The previous-hit baseline was faster than both new DXR shadow
    # variants on the two grids. Repeat it in balanced process order.
    bench.root=root
    repeats=[]
    for label in ('dynamic','tiled'):
        scene=Path(f'out/dxr-combo/{label}.rt')
        ref=bench.read_pfm(Path(f'out/dxr-combo/{label}-clas.pfm'))
        common=['--wave-stats','--sphere-grid','128','64','--move-spheres','0.00390625']
        for phase in range(4):
            for name in (('base','recent') if phase%2==0 else ('recent','base')):
                row=bench.measure(scene,common,name,[] if name=='base' else ['--clas-recent'],phase,ref)
                row.update(scene=label)
                repeats.append(row)
    (root/'confirm.json').write_text(json.dumps(repeats,indent=2)+'\n')


def select_grids():
    """Apply only a locally confirmed win to the matching benchmark fixture."""
    bench.root=root
    trials=[json.loads((root/name).read_text()) for name in ('dxr.json','confirm.json')]
    def wins(rows,label):
        def score(mode):
            a=[r for r in rows if r['scene']==label and r['mode']==mode]
            if len(a)<3 or any(r['changed'] or r['rmse']!=0 for r in a):
                return None
            return np.median([[r[k] for k in ('median','p95','wall_per_frame','mib')] for r in a],axis=0)
        base,candidate=score('base'),score('recent')
        return (base is not None and candidate is not None and
                np.all(candidate<=base*[.97,1.10,1.03,1]+[0,0,0,5]))
    selected=[]
    for label in ('dynamic','tiled'):
        use=all(wins(rows,label) for rows in trials)
        scene=Path(f'out/dxr-combo/{label}.rt')
        ref=bench.read_pfm(Path(f'out/dxr-combo/{label}-clas.pfm'))
        common=['--wave-stats','--sphere-grid','128','64','--move-spheres','0.00390625']
        row=bench.measure(scene,common,'recent' if use else 'base',['--clas-recent'] if use else [],0,ref)
        if row['changed'] and use:
            row=bench.measure(scene,common,'base',[],0,ref)
        if row['changed']:
            raise ValueError('grid reference mismatch')
        row.update(scene=label)
        selected.append(row)
    (root/'selected.json').write_text(json.dumps(selected,indent=2)+'\n')


def confirm_wave():
    """Replay a wave filter only after two quality- and latency-gated rounds."""
    bench.root=root
    scene=Path('out/interiors/kitchen/kitchen.rt')
    ref=bench.read_pfm(Path('out/dxr-combo/kitchen-clas.pfm'))
    common=['--wave-stats','--clas-triangles']
    def run(name,i):
        return bench.measure(scene,common,name,[] if name=='base' else ['--clas-wavefilter'],i,ref)
    def passes(rows):
        def score(name):
            group=[r for r in rows if r['mode']==name]
            if len(group)<3 or any(r['changed'] or r['rmse']!=0 for r in group):
                return None
            return np.median([[r[k] for k in ('median','p95','wall_per_frame','mib')] for r in group],axis=0)
        a,b=score('base'),score('wavefilter')
        return a is not None and b is not None and np.all(b<=a*[.97,1.10,1.03,1]+[0,0,0,5])
    first=[r for r in json.loads((root/'dxr.json').read_text()) if r['scene']=='kitchen']
    checks=[run(name,i) for i in range(4) for name in
            (('wavefilter','base') if i%2==0 else ('base','wavefilter'))]
    winner='wavefilter' if passes(first) and passes(checks) else 'base'
    result=run(winner,0)
    if result['changed'] and winner!='base':
        result=run('base',0)
    if result['changed']:
        raise ValueError('Kitchen reference mismatch')
    (root/'wave-confirm.json').write_text(json.dumps(dict(checks=checks,selected=result),indent=2)+'\n')


if __name__=='__main__':
    if '--vk' not in sys.argv:
        dxr()
        if full:
            confirm_wave()
        if packets and not full:
            confirm_recent()
            select_grids()
    if '--dxr' not in sys.argv:
        vulkan()
        if not glass:
            paired()
