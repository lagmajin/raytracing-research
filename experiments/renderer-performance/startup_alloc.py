"""Windows startup benchmark. Supply a scratch directory and a directory with
crt, mi, je and sn executables named <allocator>_<api>.exe, plus runtime DLLs.
Requires ray_order.py fixtures and compiled SPIR-V. Use an empty cache for cold.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time

import psutil
from live_temporal import command, update


def trial(api,label,mode,run,exe,root):
    kitchen=label=='kitchen'
    scene=Path('out/interiors/kitchen/kitchen.rt' if kitchen else
               ('out/dxr-combo/dynamic.rt' if api=='dxr' else 'out/ray-order/dynamic.rt'))
    image=root/f'{api}-{label}.pfm'
    env=dict(os.environ,RT_STUDIO_TIMING='1',RT_STUDIO_STAGES='1',RT_STARTUP_PROFILE='1')
    for key in ('RT_FAST_LOAD','RT_OBJ_BALANCE','RT_OBJ_ARENA','RT_GPU_BINARY','RT_STUDIO_STREAM','RT_STUDIO_SNAPSHOT'):
        env.pop(key,None)
    if mode=='overlap':
        env['RT_OVERLAP_INIT']='1'
        mode='arena'
    if mode=='batch':
        env['RT_FAST_LOAD']='1'
    if mode in ('parallel','arena','cold','cache','stream'):
        env['RT_OBJ_BALANCE']='1'
    if mode in ('arena','cold','cache','stream'):
        env['RT_OBJ_ARENA']='1'
    if mode in ('cold','cache','stream'):
        env['RT_GPU_BINARY']=str(root/api)
    if mode in ('cold','stream'):
        env['RT_STUDIO_STREAM']=str(root/api)
    if api=='dxr':
        flags=['--clas-triangles'] if kitchen else ['--sphere-grid','128','64','--move-spheres','0.00390625']
        cmd=[exe,scene,image,'2','42','4','--wave-stats',*flags,'--clas-nile','--clas-frames','16']
    else:
        cmd=command('vulkan',Path('build-hybrid-preview-vulkan'),scene.parent,image,'--interactive')
        cmd[0],cmd[1]=exe,scene
        cmd[7]=Path('out/ray-order')/('vk-kitchen-nilepair-42.spv' if kitchen else 'vk-dynamic-nile-42.spv')
        for flag in ('--area-samples','--indirect-samples'):
            cmd[cmd.index(flag)+1]='2'
        cmd+=['--triangle-queries','--direct-mode','full-ray','--mis','--ray-only']
        if not kitchen:
            cmd+=['--pose-triangles','16384']
    log=root/f'{api}-{label}-{mode}-{run}.log'
    peak=[0]
    done=threading.Event()
    def sample(proc):
        try:
            ps=psutil.Process(proc.pid)
            while not done.is_set():
                peak[0]=max(peak[0],ps.memory_info().peak_wset)
                done.wait(.01)
        except psutil.NoSuchProcess:
            pass
    with log.open('w') as err:
        start=time.perf_counter()
        with subprocess.Popen(cmd,stdout=subprocess.PIPE,stdin=subprocess.PIPE,stderr=err,text=True,env=env) as proc:
            thread=threading.Thread(target=sample,args=(proc,))
            thread.start()
            try:
                if api=='vk':
                    update(proc)
                    ready=1000*(time.perf_counter()-start)
                    times=[update(proc,'trace 0 0 0')[0] for _ in range(16)]
                    update(proc,'view 0 0 0')
                proc.communicate(timeout=120)
            finally:
                done.set()
                thread.join()
            if proc.returncode:
                raise RuntimeError((proc.returncode,log))
    wall=1000*(time.perf_counter()-start)
    info=log.read_text(errors='replace')
    if api=='dxr':
        meta=json.loads(Path(str(image)+'.json').read_text())
        times=meta['resident_ms']
        startup=re.search(r"startup_until_frames_ms=([\d.]+)",info)
        ready=float(startup[1]) if startup else None
    def field(pattern):
        m=re.search(pattern,info)
        return m[1] if m else None
    return dict(api=api,scene=label,mode=mode,run=run,wall=wall,ready=ready,
                load=float(field(r'startup_scene_ms=([\d.]+)') or 0),
                cpu=peak[0]/2**20,gpu=statistics.median(times[2:]),
                local=max(map(int,re.findall(r'studio_budget=\w+ local=(\d+)',info)),default=0)/2**20,
                cache=field(r'studio_scene_cache=(\w+)'),stream=field(r'studio_stream=(\w+)'),
                sha=hashlib.sha256(image.read_bytes()).hexdigest())


def report(root):
    records={}
    for api in ('dxr','vk'):
        groups={}
        for name,count in [('lib',16),('opt',26),('verify',10)]:
            rows=json.loads((root/f'{api}-{name}.json').read_text())
            if len(rows)!=count or not all(r['cpu']>0 and r['local']>0 for r in rows):
                raise ValueError((api,name))
            groups[name]=rows
        for scene in ('kitchen','dynamic'):
            values=[r for group in groups.values() for r in group if r['scene']==scene]
            if len({r['sha'] for r in values})!=1:
                raise ValueError(f'Image mismatch in {api} {scene}')
            for r in values:
                if r['mode']=='stream' and r['stream'] not in ('mapped','directstorage'):
                    raise ValueError('No packed buffer hit')
                if r['mode'] in ('cache','stream') and r['cache']!='hit':
                    raise ValueError('No scene hit')
        # Restrict tuned presets to the measured fixtures. Prefer the fastest
        # verified wall time only if both orders also reduce parsing time.
        selected={}
        for scene in ('kitchen','dynamic'):
            by_mode={}
            for row in groups['verify']:
                if row['scene']==scene:
                    by_mode.setdefault(row['mode'],[]).append(row)
            def wins(pair):
                return all(a['load']<b['load'] and a['wall']<b['wall']
                           for a,b in zip(pair,by_mode['crt']))
            eligible=[m for m,v in by_mode.items() if wins(v)]
            selected[scene]=min(['crt']+eligible,key=lambda m:sum(r['wall'] for r in by_mode[m]))
        records[api]=dict(selected=selected,**groups)
    Path('docs/measurements/startup-alloc.json').write_text(json.dumps(records,indent=2)+'\n')


def main():
    if sys.argv[1]=='report':
        report(Path(sys.argv[2]))
        return
    api,folder,binaries,group=sys.argv[1:]
    root=Path(folder).resolve()
    root.mkdir(parents=True,exist_ok=True)
    dest=Path(binaries)
    exe=dest/f'probe_{api}.exe'
    rows=[]
    for label in ('kitchen','dynamic'):
        for i in range(1 if group=='selected' else 2):
            order=['crt','mi','je','sn'] if group=='lib' else ['crt','batch','parallel','arena','cache','stream']
            if group=='selected':
                record=json.loads(Path('docs/measurements/startup-alloc.json').read_text())[api]
                order=['overlap' if api=='dxr' and label=='kitchen' else record['selected'][label]]
            if group=='verify':
                order=['crt','arena','batch'] if label=='kitchen' else ['crt','cache']
            if i:
                order.reverse()
            elif group=='opt':
                order.insert(4,'cold')
            for mode in order:
                src=dest/((mode if group=='lib' else 'crt')+'_'+api+'.exe')
                shutil.copyfile(src,exe)
                row=trial(api,label,mode,i,exe,root)
                if group=='selected':
                    expected=next(r for r in record['verify'] if r['scene']==label)
                    if row['sha']!=expected['sha']:
                        raise ValueError('Selected image mismatch')
                rows.append(row)
                print(label,mode,round(row['load']),round(row['wall']),row['cache'],row['stream'],row['sha'][:8],flush=True)
                (root/f'{api}-{group}.json').write_text(json.dumps(rows,indent=2)+'\n')


if __name__=='__main__':
    main()
