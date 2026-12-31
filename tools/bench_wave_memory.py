"""Isolated global Wavefront sidecars for the RTX 4070 Ti memory experiment."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from pathlib import Path
import subprocess,re,argparse
import numpy as np
from render import ROOT,command,read_pfm

def build(prefix,flags):
    jobs=[['glslangValidator','-V','--target-env','vulkan1.2','-S','comp','-DRT_PATH_WAVE=1',
           *flags,'shaders/nri_hybrid_direct_shadow.comp','-o',str(prefix)+'vk.wave']]
    for checker in ('','.checker'):
        for phase in range(3):
            jobs.append(['dxc','-T','cs_6_5','-E','main','-O3','-DRT_PATH_WAVE=1','-DRT_NO_STATS=1',
                         *flags,*(['-DRT_CHECKER=1'] if checker else []),f'-DWF_PHASE={phase}',
                         '-Fo',f'{prefix}dx.wave{checker}.{phase}','shaders/pathtrace.hlsl'])
    with ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(lambda cmd:subprocess.run(cmd,cwd=ROOT,check=True),jobs))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    folder=args.out.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    modes=['base','early','share','both']
    for m in modes:
        flags=[]
        if m in ('early','both'): flags.append('-DWF_EARLY_WEIGHT=1')
        if m in ('share','both'): flags.append('-DWF_SHARE_EMITTER=1')
        build(folder/m,flags)
    for api in ('dxr','vulkan'):
        a=SimpleNamespace(backend=api,build=None,scene=args.scene.resolve(),spp=4,depth=4,guides=None,seed=42)
        for r in range(2):
            for m in modes[::1 if r==0 else -1]:
                film=folder/f'{api}-{m}-{r}.pfm'
                cmd,env=command(a,film,False)
                env['RT_GRID_WAVE']=str(folder/(m+('dx' if api=='dxr' else 'vk')))
                with film.with_suffix('.log').open('w') as log:
                    subprocess.run(cmd,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
                key='gpu_dispatch_ms' if api=='dxr' else 'workload_ms'
                t=re.search(key+r'=([0-9.eE+-]+)',film.with_suffix('.log').read_text()).group(1)
                rgb=read_pfm(film)
                assert np.isfinite(rgb).all()
                if r==0 and m=='base': ref=rgb
                print(api,m,t,np.max(abs(rgb-ref)),np.mean((rgb-ref)**2),flush=True)

if __name__=='__main__':
    main()
