"""Compare two Windows Release builds of the same renderer on Kitchen."""
import json
import os
from pathlib import Path
import statistics
import shutil
import tempfile
import subprocess
import sys
import time

import numpy as np
from live_temporal import command, update
from dxr_resident import read_pfm


def trial(api,exe,image):
    scene=Path('out/interiors/kitchen/kitchen.rt')
    if api=='dxr':
        cmd=[exe,scene,image,'2','42','4','--wave-stats','--clas-triangles','--clas-nile','--clas-frames','16']
        start=time.perf_counter()
        subprocess.run(cmd,check=True,capture_output=True,timeout=120)
        wall=1000*(time.perf_counter()-start)
        meta=json.loads(Path(str(image)+'.json').read_text())
        t=meta['resident_ms'][2:]
        return dict(wall=wall,load=meta['scene_load_ms'],geometry=meta['geometry_ms'],gpu=statistics.median(t))
    cmd=command('vulkan',Path('build-hybrid-preview-vulkan'),scene.parent,image,'--interactive')
    cmd[0]=exe
    cmd[7]=Path('out/ray-order/vk-kitchen-nilepair-42.spv')
    for flag in ('--area-samples','--indirect-samples'):
        cmd[cmd.index(flag)+1]='2'
    cmd+=['--triangle-queries','--direct-mode','full-ray','--mis','--ray-only']
    start=time.perf_counter()
    with image.with_suffix('.log').open('w') as log, subprocess.Popen(cmd,stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=log,text=True) as p:
        try:
            update(p)
            ready=1000*(time.perf_counter()-start)
            t=[update(p,'trace 0 0 0')[0] for _ in range(16)]
            update(p,'view 0 0 0')
        finally:
            p.stdin.close()
            p.wait(timeout=30)
    return dict(wall=1000*(time.perf_counter()-start),ready=ready,gpu=statistics.median(t[2:]))


if __name__=='__main__':
    api=sys.argv[1]
    same='--same-name' in sys.argv
    paths=[Path(arg) for arg in sys.argv[2:] if arg!='--same-name']
    assert api in ('dxr','vk') and len(paths)==2
    check=subprocess.run([paths[1]],capture_output=True,env=dict(os.environ,RT_ALLOCATOR_LOG='1'),timeout=30)
    if b'tbbmalloc_proxy status=0' not in check.stderr:
        raise RuntimeError('oneTBB proxy unavailable')
    root=Path('out/ray-order')
    rows=[]
    if same:
        with tempfile.NamedTemporaryFile(dir=paths[0].parent,suffix='.exe',delete=False) as temp:
            staged=Path(temp.name)
    for i,index in enumerate([1,0,0,1] if same else [0,1,1,0,1,0,0,1]):
        image=root/f'{api}-allocator.pfm'
        if same:
            shutil.copyfile(paths[index],staged)
        row=trial(api,staged if same else paths[index],image)
        x=read_pfm(image)
        if not i:
            ref=x
        assert np.array_equal(ref,x)
        row['allocator']='tbb' if index else 'crt'
        print(row,flush=True)
        rows.append(row)
        suffix='-same' if same else ''
        (root/f'{api}-allocator{suffix}.json').write_text(json.dumps(rows,indent=2)+'\n')
    if same:
        staged.unlink()
