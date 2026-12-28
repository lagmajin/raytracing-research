"""Equal quality check. Time both subframes including GPU averaging and final transfer."""
from transport_sweep import command,root,out,read_pfm,Path,json,np,subprocess
import re,sys

for room,extra in ([('kitchen',64)] if '--extend' in sys.argv else [('kitchen',48),('bathroom',40)]):
    reference=read_pfm(out/f'reference-vulkan-{room}.pfm')
    for mode,n in [('base',32),('policy',extra),('policy',extra),('base',32)]:
        path=out/f'match-{room}-{mode}-{2*n}.pfm'
        cmd=command('vulkan',Path('build-hybrid-preview-vulkan'),root/room,path,'--local-scene')
        cmd[7]=Path('build-hybrid-preview-vulkan/cuts')/(mode+'.spv')
        cmd[cmd.index('--area-samples')+1]=cmd[cmd.index('--indirect-samples')+1]=str(n)
        cmd+=['--mis','--shadow-segment','offset-origin','--resident-frames','2','--gpu-mean']
        if mode=='policy':
            cmd.append('--paired-rr')
        p=subprocess.run(cmd,capture_output=True,text=True)
        if p.returncode:
            raise RuntimeError(p.stderr[-600:])
        ms=float(re.search(r'workload_ms=([\d.]+)',p.stdout+p.stderr)[1])
        delta=read_pfm(path)-reference
        mse=float(np.mean(delta**2))
        print(json.dumps(dict(room=room,spp=2*n,mode=mode,gpu_ms=ms,mse=mse,rmse=mse**.5)),flush=True)
