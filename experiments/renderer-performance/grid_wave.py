"""Build experimental kernels and compare plain global queues on Windows."""
import os, subprocess as sp, json, re, sys, hashlib
from pathlib import Path
import numpy as np
root=Path('out/grid-wave')
root.mkdir(exist_ok=True)
b=Path('build-hybrid-preview-vulkan')
s=b/'nri-shaders'
modes=['base','radix','rebuild','grid','both']
def build(mode,extra=()):
    flags=['-DRT_PATH_WAVE=1',*extra]
    if mode in ('grid','both','rebuild'): flags.append('-DWF_GRID=1')
    if mode=='rebuild': flags.append('-DWF_GRID_REBUILD=1')
    if mode in ('radix','both'): flags.append('-DWF_RADIX=1')
    prefix=str(root/mode)+'.wave'
    sp.run(['glslangValidator','-V','--target-env','vulkan1.2','-S','comp',*flags,'shaders/nri_hybrid_direct_shadow.comp','-o',prefix],check=True)
    for checker in [False,True]:
        for phase in range(3):
            key=('.checker.' if checker else '.')+str(phase)
            sp.run(['dxc','-T','cs_6_5','-E','main','-O3',*flags,'-DRT_NO_STATS=1',f'-DWF_PHASE={phase}',*(['-DRT_CHECKER=1'] if checker else []),'-Fo',prefix+key,'shaders/pathtrace.hlsl'],check=True)
def run(api,scene,mode,spp=2):
    src='out/interiors/kitchen/kitchen.rt' if scene=='kitchen' else root/(scene+'.rt')
    if scene!='kitchen':
        lines=Path('out/ray-order/dynamic.rt').read_text().splitlines()
        for j,line in enumerate(lines):
            if scene=='moved' and line.startswith('quad blue ') and j%2:
                parts=line.split()
                parts[2]=str(float(parts[2])+1/256)
                lines[j]=' '.join(parts)
        lines.append('quad lamp 0.4 1.98 -0.325 0.3 0 0 0 0 0.65')
        src.write_text('\n'.join(lines)+'\n')
    out=root/f'{api}-{scene}-{mode}-{spp}.pfm'
    env=dict(os.environ,RT_GRID_WAVE=str(root/mode),RT_FAST_LOAD='1',RT_STUDIO_TIMING='1',RT_STUDIO_STAGES='1')
    if api=='dx':
        cmd=['out/build722/Release/rt_dxr_agility.exe',src,out,str(spp),'42','3','--no-stats']
    else:
        cmd=[b/'Release/rt_nri_vk_gbuffer_probe.exe',src,s/'nri_gbuffer.vert.spv',s/'nri_gbuffer.frag.spv','--position-mode','ray-plane','--direct-shadow',s/'nri_hybrid_direct_shadow.comp.spv',out,'--no-visibility','--allow-ambiguous-edges','--indirect-bounces','2','--indirect-samples',str(spp),'--area-samples','1']
    log=out.with_suffix('.log')
    with log.open('w') as f:
        sp.run(cmd+['--path-global'],stdout=f,stderr=sp.STDOUT,env=env,check=True)
    log=log.read_text()
    times=list(map(float,re.search(r'studio_samples_ms=([0-9.,e+-]+)',log)[1].split(',')))
    assert len(times)==spp
    data=out.read_bytes()
    im=np.frombuffer(data.split(b'\n',3)[-1],dtype='<f4')
    assert np.isfinite(im).all() and im.max()>0
    return im,dict(api=api,scene=scene,mode=mode,spp=spp,ms=float(np.median(times[2:])),times=times,
                   mib=max(map(int,re.findall(r'local=(\d+)',log)))/2**20,sha=hashlib.sha256(data).hexdigest())
def bench(api):
    rows=[]
    for scene in ('kitchen','dynamic','moved'):
        ref,_=run(api,scene,'base',32)
        for order in (modes,modes[::-1]):
            for mode in order:
                x,r=run(api,scene,mode,8)
                r['mse']=float(np.mean((x-ref)**2,dtype=np.float64))
                rows.append(r)
                print(scene,mode,r['ms'],r['mib'],r['mse'],r['sha'][:8],flush=True)
                (root/(api+'.json')).write_text(json.dumps(rows,indent=2)+'\n')
def confirm():
    rows=[]
    for mode in ('radix','base','base','radix'):
        _,r=run('vk','kitchen',mode,8)
        rows.append(r)
        print(mode,r['ms'],r['sha'][:8],flush=True)
    assert len({r['sha'] for r in rows})==1
    (root/'confirm.json').write_text(json.dumps(rows,indent=2)+'\n')

if __name__=='__main__':
    if 'build' in sys.argv:
        for mode in modes: build(mode)
    elif 'selected' in sys.argv:
        api,scene=sys.argv[2:4]
        if api not in ('dx','vk') or scene not in ('kitchen','dynamic','moved'):
            raise ValueError('expected dx|vk kitchen|dynamic|moved')
        mode='radix' if (api,scene)==('vk','kitchen') else 'base'
        print(run(api,scene,mode,8)[1])
    elif 'confirm' in sys.argv: confirm()
    elif 'bench' in sys.argv: bench(sys.argv[2])
    else: print(run(*sys.argv[1:4],8)[1])
