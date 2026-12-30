"""Resident Blender control for timing the original offline Studio finish."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from studio_service import Studio


def wait_for(proc, key):
    for line in proc.stdout:
        if line.strip()==key:
            return
    raise RuntimeError(f'Blender finish stopped before {key}')


def run(proc,scene,out):
    wait_for(proc,'finish_ready')
    for spp in (12,48):
        for api in ('dxr','vulkan'):
            path=out/f'{api}-{spp}.pfm'
            rows=[]
            with Studio(api,scene,path,spp) as session:
                for _ in range(4):
                    start=time.perf_counter()
                    row=session.render()
                    print(path,file=proc.stdin,flush=True)
                    wait_for(proc,'finish_done')
                    row['end_ms']=(time.perf_counter()-start)*1000
                    rows.append(row)
            path.with_suffix('.json').write_text(json.dumps(dict(cold=rows[0],runs=rows[1:]),indent=2)+'\n')
            print(api,spp,[r['end_ms'] for r in rows],flush=True)


if __name__=='__main__':
    bpy,blend,oidn,scene,out=map(Path,sys.argv[1:])
    out.mkdir(parents=True,exist_ok=True)
    for k in list(os.environ):
        if k.startswith('RT_STUDIO_'): del os.environ[k]
    os.environ.update(RT_STUDIO_GLASS='1',RT_STUDIO_NORMAL='1',RT_STUDIO_NTC='quality')
    cmd=[bpy,Path(__file__).with_name('studio_finish.py'),'--serve','--ev','-1',blend,oidn]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as proc:
        try:
            run(proc,scene,out)
        finally:
            proc.stdin.close()
