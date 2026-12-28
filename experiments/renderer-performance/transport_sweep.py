"""Resident A/B. Run from project root after building the two optional shader targets."""
import json, subprocess, sys, time, tempfile
from pathlib import Path
import numpy as np
from live_temporal import command,update
sys.path.insert(0,'tools')
from pfm import read_pfm

out=Path('out/transport')
out.mkdir(exist_ok=True)
root=Path('out/interiors')


def measure(api,room,spp,mode,relight=False,area=None,pilot=False):
    d=root/room
    f=out/f'{api}-{room}-{spp}-{mode}-{int(relight)}.pfm'
    if area is not None:
        f=f.with_name(f'{f.stem}-area{area}-pilot{int(pilot)}.pfm')
    cmd=command(api,Path('build-hybrid-preview-'+api),d,f,'--interactive')
    if relight:
        src=Path(cmd[1])
        target=src.with_name('transport-half-light.rt')
        lines=[]
        for line in src.read_text().splitlines():
            w=line.split()
            if len(w)>=6 and w[0]=='material' and w[2]=='light':
                w[3:6]=[str(0.5*float(v)) for v in w[3:6]]
                line=' '.join(w)
            lines.append(line)
        target.write_text('\n'.join(lines)+'\n')
        cmd[1]=target
    if api=='dxr':
        cmd[3]=str(spp)
        if mode in ['policy','combined','route']:
            cmd.append('--transport-policy')
        if mode in ['combined','proj']:
            cmd.append('--projected-shadows')
    else:
        cmd[7]=Path('build-hybrid-preview-vulkan/cuts')/({'rr':'base','route':'policy'}.get(mode,mode)+'.spv')
        if pilot:
            cmd[7]=out/'pilot.spv'
        cmd[cmd.index('--area-samples')+1]=str(area if area is not None else max(2,spp))
        cmd[cmd.index('--indirect-samples')+1]=str(spp)
        cmd+=['--shadow-segment','offset-origin','--mis']
    if mode in ['policy','combined','rr']:
        cmd.append('--paired-rr')
    start=time.perf_counter()
    with tempfile.TemporaryFile() as log, f.with_suffix('.log').open('w') as err:
        monitor=subprocess.Popen(['nvidia-smi','--query-gpu=memory.used','--format=csv,noheader,nounits','-lms','100'],stdout=log)
        try:
            with subprocess.Popen(cmd,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err) as proc:
                try:
                    update(proc)
                    setup=time.perf_counter()-start
                    update(proc,'trace 0 0 0')
                    n=7 if spp<=4 else 4
                    still=[update(proc,'trace 0 0 0') for i in range(n)]
                    motion=[update(proc,f'trace {i*.005} 0 0') for i in range(1,n+1)]
                    update(proc,'view 0 0 0')
                finally:
                    if proc.poll() is None:
                        print('quit',file=proc.stdin,flush=True)
        finally:
            monitor.terminate()
            monitor.wait()
        log.seek(0)
        peak=max([int(l) for l in log if l.strip().isdigit()],default=None)
    refpath=d/(api+'-ref64.pfm')
    ref=read_pfm(refpath)
    im=read_pfm(f)
    assert im.shape==ref.shape==(1080,1920,3)
    if relight:
        ref*=0.5
    mse=float(np.mean((im-ref)**2))
    a=np.median(still,axis=0)
    b=np.median(motion,axis=0)
    item=dict(api=api,room=room,spp=spp,mode=mode,relight=relight,
              setup_s=setup,device_mib=peak,static_ms=a.tolist(),motion_ms=b.tolist(),
              fps=1000/a[0],motion_fps=1000/b[0],mse=mse,rmse=mse**.5)
    item.update(area=area,pilot=pilot)
    print(json.dumps(item),flush=True)
    with (out/'frames.jsonl').open('a') as stream:
        print(json.dumps(item),file=stream)
    return item,f


if __name__=='__main__':
    if '--holdout' in sys.argv:
        # Give unrelated GPU jobs a chance to finish before short timing runs.
        for _ in range(30):
            used=subprocess.check_output(['nvidia-smi','--query-gpu=memory.used',
                                          '--format=csv,noheader,nounits'],text=True)
            if int(used.splitlines()[0])<4500:
                break
            time.sleep(2)
        for room in ['bathroom','kitchen']:
            for api in ['dxr','vulkan']:
                for mode in ['policy','base','base','policy']:
                    measure(api,room,1,mode)
        sys.exit(0)
    for spp in [1,4,16,64]:
        for room in ['bathroom','kitchen']:
            for api in ['dxr','vulkan']:
                for mode in (['base','route','rr','policy','proj','combined'] if spp==4 else ['base','policy']):
                    measure(api,room,spp,mode)
                if spp==4:
                    for mode in ['base','policy']:
                        measure(api,room,spp,mode,True)
