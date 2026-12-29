"""Run from repo root after building the two renderer targets and cuts variants."""
from pathlib import Path
import json, re, subprocess, sys, time, tempfile
import numpy as np
sys.path.insert(0, 'tools')
from pfm import read_pfm

out = Path('out/cuts')
out.mkdir(exist_ok=True)
scenes = dict(shield='scenes/projected_shadow.rt', cornell='scenes/cornell.rt',
              bathroom='out/interiors/bathroom/bathroom.rt', kitchen='out/interiors/kitchen/kitchen.rt')
vk = 'build-hybrid-preview-vulkan/Release/rt_nri_vk_gbuffer_probe.exe scenes/projected_shadow.rt build-hybrid-preview-vulkan/nri-shaders/nri_gbuffer.vert.spv build-hybrid-preview-vulkan/nri-shaders/nri_gbuffer.frag.spv --position-mode ray-plane --direct-shadow out/proj.spv out/testvk.pfm --no-visibility --allow-ambiguous-edges --area-samples 32 --shadow-segment offset-origin --indirect-bounces 1 --indirect-samples 1 --local-scene --resident-frames 6'.split()
dx = 'build-hybrid-preview-dxr/Release/rt_dxr.exe scenes/projected_shadow.rt out/testdx.pfm 8 42 2 --resident 5 --compact-mesh --local-scene --projected-shadows'.split()[:-1]

def triangulate_cornell():
    # The raster primary accepts triangles only. Preserve both occluders.
    lines=[]
    for line in Path(scenes['cornell']).read_text().splitlines():
        if not line.startswith('sphere '):
            lines.append(line.replace('size 64 64','size 512 512'))
            continue
        _,mat,*args=line.split()
        center=np.array(args[:3],float)
        radius=float(args[-1])
        def vertex(i,j):
            a,b=i*np.pi/16,(j%32)*np.pi/16
            if i==0 or i==16:
                return center+radius*np.array([0,1 if i==0 else -1,0])
            return center+radius*np.array([np.sin(a)*np.cos(b),np.cos(a),np.sin(a)*np.sin(b)])
        for i in range(16):
            for j in range(32):
                a,b,c,d=vertex(i,j),vertex(i,j+1),vertex(i+1,j),vertex(i+1,j+1)
                for x,y,z in [(a,b,c),(c,b,d)]:
                    if np.array_equal(x,y) or np.array_equal(x,z) or np.array_equal(y,z):
                        continue
                    assert np.dot(np.cross(y-x,z-x),x-center)>0
                    lines.append('triangle '+mat+' '+' '.join(map(str,np.concatenate([x,y-x,z-x]))))
    return '\n'.join(lines)+'\n'


def run(api, name, mode, frames, samples=None, seed=42):
    suffix = '' if samples is None else f'-{samples}'
    if seed!=42:
        suffix+=f'-seed{seed}'
    path = out / f'{api}-{name}-{mode}{suffix}.pfm'
    cmd = (vk if api == 'vk' else dx).copy()
    cmd[1] = scenes[name]
    cmd[-1 if api == 'vk' else cmd.index('--resident')+1] = str(frames)
    if api == 'vk':
        if samples is not None:
            cmd[cmd.index('--area-samples')+1] = str(samples)
        i = cmd.index('--direct-shadow')+1
        cmd[i] = f'build-hybrid-preview-vulkan/cuts/{mode}.spv'
        if seed!=42:
            cmd[i]=str(out/f'{mode}-{seed}.spv')
        cmd[i+1] = str(path)
        if mode in ('window','pilot','adaptive'):
            cmd[i] = 'build-hybrid-preview-vulkan/cuts/'+dict(window='window',pilot='base',adaptive='proj')[mode]+'.spv'
            cmd.append('--adaptive-area')
        if name == 'cornell':
            cmd[1] = str(out/'box.rt')
            Path(cmd[1]).write_text(triangulate_cornell())
    else:
        cmd[2] = str(path)
        cmd[4] = str(seed)
        if samples is not None:
            cmd[3]=str(samples)
        if mode == 'proj':
            cmd.append('--projected-shadows')
    with tempfile.TemporaryFile() as log:
        monitor = subprocess.Popen(['nvidia-smi','--query-gpu=memory.used,clocks.sm',
                                    '--format=csv,noheader,nounits','-lms','100'],stdout=log)
        try:
            start = time.perf_counter()
            p = subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
            wall = time.perf_counter()-start
        finally:
            monitor.terminate()
            monitor.wait()
        log.seek(0)
        memory = [int(l.split(b',')[0]) for l in log if b',' in l]
    path.with_suffix('.log').write_text(p.stdout)
    if p.returncode:
        raise RuntimeError(p.stdout[-400:])
    im = read_pfm(path, dtype=np.float32)
    stats = dict(scene=name,api=api,mode=mode,seconds=round(wall,3),frames=frames,device_peak_mib=max(memory,default=None))
    if api=='vk':
        stats.update(ms=float(re.search(r'workload_ms=([\d.]+)',p.stdout)[1])/frames,
                     build=float(re.search(r'gpu_as_build_ms=([\d.]+)',p.stdout)[1]))
        if 'audit' in mode:
            stats.update(totals=im.sum((0,1),dtype=np.float64).tolist())
    else:
        d=json.loads(Path(str(path)+'.json').read_text())
        gpu,wall=np.median(d['resident_ms'][1:],axis=0)
        stats.update(ms=gpu,wall=wall,build=d['gpu_as_build_ms'],rays=d['shadow_rays'])
    stats.update(seed=seed)
    reference=out/f'{api}-{name}-base{suffix}.pfm'
    if samples is not None:
        stats.update(samples=samples)
        reference=out/f'{api}-{name}-base-{64 if api=="vk" else 32}.pfm'
    if not mode.startswith('audit') and (mode!='base' or samples is not None) and reference.exists():
        delta=im.astype(float)-read_pfm(reference)
        stats.update(mse=float((delta**2).mean()),changed=int(np.any(delta!=0,axis=-1).sum()))
    print(json.dumps(stats),flush=True)
    with (out/'runs.jsonl').open('a') as f:
        print(json.dumps(stats),file=f)
    return im,stats

if __name__=='__main__':
    if '--bisect' in sys.argv:
        # Reuse one PFM per variant. Keep only timing records and counts.
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            out=Path(tmp)
            for name in ("shield","cornell","bathroom","kitchen"):
                ref=None
                for mode in ("proj","bisect","bisect","proj","audit1","audit_bisect"):
                    audit=mode.startswith("audit")
                    im,stats=run("vk",name,mode,1 if audit else 24)
                    if not audit:
                        if ref is None:
                            ref=im
                        diff=np.abs(im-ref)
                        print(json.dumps(dict(scene=name,mode=mode,changed=int(np.any(diff!=0,axis=2).sum()),
                                              maximum=float(diff.max()))),flush=True)
                    (out/f"vk-{name}-{mode}.pfm").unlink()
        sys.exit(0)
    steady='--steady' in sys.argv
    pilot='--pilot' in sys.argv
    if '--dx-budget' in sys.argv:
        for name,count in dict(shield=7,bathroom=7,kitchen=8,cornell=8).items():
            for mode,samples in [('base',32),('base',8),('proj',count)]:
                run('dx',name,mode,9,samples)
        sys.exit(0)
    if '--variance' in sys.argv or '--vk-variance' in sys.argv:
        api='vk' if '--vk-variance' in sys.argv else 'dx'
        if api=='vk':
            for mode in ['base','proj']:
                for seed in range(101,105):
                    flags=['-DRT_PROJECTED_CUTS=1'] if mode=='proj' else []
                    subprocess.run(['glslangValidator','-V','--target-env','vulkan1.2',
                                    *flags,f'-DRT_AREA_TEST_SEED={seed}',
                                    'shaders/nri_hybrid_direct_shadow.comp','-o',
                                    str(out/f'{mode}-{seed}.spv')],check=True)
        for name in ('bathroom','kitchen','cornell','shield'):
            mean=0
            m2=0
            times=[]
            for i,seed in enumerate((101,102,103,104),1):
                ref,t0=run(api,name,'base',9 if api=='dx' else 48,seed=seed)
                im,t1=run(api,name,'proj',9 if api=='dx' else 48,seed=seed)
                if not np.array_equal(im,ref):
                    raise ValueError((name,seed,'image changed'))
                delta=ref.astype(float)-mean
                mean+=delta/i
                m2+=np.sum(delta*(ref-mean))
                times.append([t0['ms'],t1['ms']])
            variance=m2/(3*ref.size)
            print(name,'variance',variance,'variance_ms',variance*np.mean(times,axis=0),flush=True)
        sys.exit(0)
    if '--budget' in sys.argv:
        for name,count in dict(shield=60,bathroom=29,kitchen=28,cornell=32).items():
            for mode,samples in [('base',64),('base',32),('proj',count)]:
                run('vk',name,mode,48,samples)
        sys.exit(0)
    for name in [a for a in sys.argv[1:] if not a.startswith('--')] or scenes:
        for api in ['vk','dx']:
            modes=['base','proj','proj','base']
            if api=='vk':
                modes=['base','point','proj','proj','point','base'] if steady else modes+['audit0','audit1']
            if pilot:
                modes=['pilot','adaptive','window','window','adaptive','pilot'] if api=='vk' else []
            for mode in modes:
                try:
                    run(api,name,mode,(48 if api=='vk' else 25) if steady else (1 if 'audit' in mode else 9))
                except Exception as e:
                    raise RuntimeError((name,api,mode)) from e
