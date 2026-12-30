"""Offline selection for the DXR preview renderer. Run dxr_mixed.py 1 --combo first for fixtures."""
import argparse
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time

import numpy as np
from mis_auto130 import read_pfm

exe = Path('out/build722/Release/rt_dxr_agility.exe')
root = Path('out/dxr-resident')
root.mkdir(exist_ok=True)
frames = 16


def measure(scene, common, mode, flags, phase, reference):
    image = root / (scene.stem + '.pfm')
    args = [*common, *flags, '--clas-frames', str(frames)]
    start = time.perf_counter()
    run = subprocess.run([exe, scene, image, '2', '42', '4', *args],
                         env=dict(os.environ, RT_STUDIO_TIMING='1'), capture_output=True, timeout=120)
    if run.returncode:
        raise RuntimeError((mode, run.stderr[-500:]))
    elapsed = time.perf_counter() - start
    data = json.loads(Path(str(image)+'.json').read_text())
    pixels = read_pfm(image)
    if not np.isfinite(pixels).all() or not pixels.max() > 0:
        raise ValueError(mode)
    draw = data['resident_ms']
    update = data['clas_update_ms']
    assert len(draw) == len(update) == frames
    costs = [a+b for a,b in zip(draw, update)][2 if frames > 2 else 0:]
    peak = max(map(int, re.findall(rb'studio_budget=\w+ local=(\d+)', run.stderr)))
    row = dict(mode=mode, phase=phase, args=args, seconds=elapsed, draw=draw, update=update,
               median=statistics.median(costs), p95=float(np.percentile(costs,95)),
               mib=peak/2**20, build=data['gpu_as_build_ms'],
               changed=int(np.any(reference!=pixels,axis=2).sum()),
               rmse=float(np.sqrt(np.mean((reference-pixels)**2))))
    if 'clas_wall_ms' in data:
        row['wall_per_frame']=data['clas_wall_ms']/frames
    print(scene.stem, phase, mode, round(row['median'],4), row['changed'],flush=True)
    return row


def eligible(r, base):
    if 'wall_per_frame' in r and r['wall_per_frame'] > base['wall_per_frame']*1.03:
        return False
    return (not r['changed'] and r['median'] < .97*base['median']
            and r['p95'] <= 1.10*base['p95'] and r['mib'] <= base['mib']+5)


def tune(label, replay=False):
    dynamic = label != 'kitchen'
    scene = Path('out/dxr-combo/'+label+'.rt' if dynamic else 'out/interiors/kitchen/kitchen.rt')
    common = ['--sphere-grid','128','64','--move-spheres','0.00390625'] if dynamic else []
    ref = read_pfm(Path('out/dxr-combo/'+label+'-clas.pfm'))
    pos = ['--object-positions']
    gpu = ['--gpu-cluster-args']
    relocate = ['--move-clas']
    modes = {'base':[], 'pos':pos, 'args':gpu, 'move':relocate,
             'args-move':gpu+relocate, 'move-pos':relocate+pos,
             'args-move-pos':gpu+relocate+pos}
    modes['coherent'] = ['--clas-order'] if dynamic else ['--clas-triangles','--clas-order','--wave-stats']
    if not dynamic:
        modes.update({'tri':['--clas-triangles'], 'tri-wave':['--clas-triangles','--wave-stats']})
    if dynamic:
        tr = ['--translate-partitions']
        modes.update({'tr':tr,'tr-pos':tr+pos,'tr-args-pos':tr+gpu+pos,
                      'tr-move-pos':tr+relocate+pos})
    rows = []
    def run(name, phase):
        row = measure(scene, common, name, modes[name], phase, ref)
        rows.append(row)
        if name=='base' and row['changed']:
            raise ValueError('Base differs from single-frame reference')
        return row
    profile = root / (label+'.json')
    if replay:
        # Never execute command-line arguments from a saved report.
        chosen = json.loads(profile.read_text())['selected']
        if chosen not in modes:
            raise ValueError('Unknown profile mode')
        result = run(chosen,'replay')
        if result['changed']:
            result = run('base','fallback')
        (root/(label+'-replay.json')).write_text(json.dumps(result,indent=2)+'\n')
        return
    for name in modes:
        run(name, 'pilot')
    candidates = sorted([r for r in rows if eligible(r,rows[0])],key=lambda r:r['median'])
    chosen = 'base'
    for candidate in candidates[:2]:
        name = candidate['mode']
        a = run(name,'check1')
        b = run('base','check1')
        c = run('base','check2')
        d = run(name,'check2')
        if eligible(a,b) and eligible(d,c):
            chosen = name
            break
    if not candidates:
        run('base','check1')
    final = run(chosen,'selected')
    if final['changed']:
        raise ValueError('Selected mode failed verification')
    profile.write_text(json.dumps(dict(scene=str(scene),selected=chosen,
        flags=final['args'], trials=rows),indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--replay',action='store_true',help='Apply an existing local selection and verify the resulting image')
    parser.add_argument('scenes',nargs='*')
    options=parser.parse_args()
    for label in options.scenes or ['dynamic','tiled','kitchen']:
        if label not in ('dynamic','tiled','kitchen'):
            parser.error('Expected dynamic, tiled or kitchen')
        tune(label,options.replay)
