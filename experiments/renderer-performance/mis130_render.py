import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from live_temporal import command, update
sys.path.insert(0,'tools')
from pfm import read_pfm

def render(api,room,out,tag,flags,small=False,*,binary=None,frames=24,warmup=5):
    dx=api=='dxr'
    build=Path('build-hybrid-preview-'+api)
    target=build/'pathtrace.dxil.checker.local.policy'

    shader=out/f'{api}-{tag}.bin'
    image=shader.with_suffix('.pfm')
    flags=['-DRT_TRANSPORT_POLICY=1',*flags]
    if small and not dx:
        flags.append('-DRT_AREA_TEST_SEED=307')
    compile_cmd=(['dxc','-T','cs_6_5','-E','main','-O3','-DRT_CHECKER=1','-DRT_LOCAL_CLOTH=1',
                  *flags,'-Fo',shader,'shaders/pathtrace.hlsl'] if dx else
                 ['glslangValidator','-V','--target-env','vulkan1.2','-S','comp',*flags,
                  'shaders/nri_hybrid_direct_shadow.comp','-o',shader])
    if binary is not None and binary.is_file():
        shader=binary
    else:
        subprocess.run(compile_cmd,check=True,stdout=subprocess.DEVNULL)
        if binary is not None:
            shader.replace(binary)
            shader=binary
    cmd=command(api,build,room,image,'--interactive')
    if small:
        cmd[1]=room/'small.rt'
    if dx:
        target.write_bytes(shader.read_bytes())
        cmd[3]='2'
        if small:
            cmd[4]='307'
        cmd.append('--transport-policy')
    else:
        cmd[7]=shader
        cmd[cmd.index('--area-samples')+1]='4'
        cmd[cmd.index('--indirect-samples')+1]='2'
        cmd+=['--direct-mode','full-ray','--mis']
    log=image.with_suffix('.log')
    start=time.perf_counter()
    with log.open('w') as err, subprocess.Popen(cmd,text=True,stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=err) as proc:
        try:
            update(proc)
            ready=time.perf_counter()-start
            times=[update(proc,'trace 0 0 0')[0] for _ in range(2 if small else warmup+frames)]
            update(proc,'view 0 0 0')
        finally:
            if proc.poll() is None:
                print('quit',file=proc.stdin,flush=True)
    if proc.returncode or 'policy disabled' in log.read_text():
        raise RuntimeError(log.read_text()[-500:])
    return read_pfm(image),ready,times[warmup:],hashlib.sha256(image.read_bytes()).hexdigest()
