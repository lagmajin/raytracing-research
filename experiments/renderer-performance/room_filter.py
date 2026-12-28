"""Resident Kitchen 4 spp. Only the last resolved frame crosses to the CPU."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

import numpy as np
from PIL import Image
from room_shutter import command, display, material_scene, read_pfm, root


def measure(mode, output, batches):
    build=Path('build-hybrid-preview-vulkan')
    folder=root/'kitchen'
    pfm=output.with_suffix('.pfm')
    cmd=command('vulkan',build,folder,pfm,'--local-scene')
    cmd[7]=build/'cuts/roomrapid.spv'
    cmd[cmd.index('--area-samples')+1]='2'
    cmd[cmd.index('--indirect-bounces')+1]='1'
    cmd+=['--ssaa','2','--ray-only','--packed-vertices','--triangle-positions','vertex-buffer',
          '--direct-mode','full-ray','--mis','--shadow-segment','offset-origin','--pipeline-setup',
          '--timing-batches',str(batches),'--room-resolve',build/'cuts/resolve.spv',mode]
    if mode=='ref64':
        cmd[-1]='box'
        cmd+=['--gpu-mean','--resident-frames','16']
    with tempfile.NamedTemporaryFile(mode='w',dir=folder,suffix='.rt',delete=False) as f:
        f.write(material_scene(folder,True))
    cmd[1]=f.name
    try:
        p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        output.with_suffix('.log').write_text(p.stdout,encoding='utf8')
        p.check_returncode()
    finally:
        Path(f.name).unlink()
    x=read_pfm(pfm)
    if x.shape!=(1080,1920,3) or not np.isfinite(x).all():
        raise ValueError('invalid film')
    Image.fromarray(display(x)).save(output.with_suffix('.png'))
    def times(key):
        return np.array(list(map(float,re.findall(key+r'=([0-9.]+)',p.stdout))))
    draw=times('batch_ms')
    resolve=times('resolve_ms')[:-1]
    cuda=times('cuda_filter_ms')[:-1] if mode=='cuda' else np.zeros_like(draw)
    if not all(len(a)==batches-1 for a in (draw,resolve,cuda)):
        raise ValueError('incomplete timer data')
    total=(draw+resolve+cuda)[4:]
    print(mode,'median draw/resolve/filter/sum, p95, <=5 ms',
          *(round(float(np.median(a[4:])),4) for a in (draw,resolve,cuda)),
          np.median(total),sorted(total)[int(np.ceil(.95*len(total)))-1],int((total<=5).sum()),flush=True)
    return dict(mode=mode,draw=draw.tolist(),resolve=resolve.tolist(),cuda=cuda.tolist(),
                setup=times('cuda_setup_ms').tolist())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--modes',nargs='+',choices=['box','quick','cuda','ref64'],default=['box','quick'])
    args=parser.parse_args()
    args.folder.mkdir(parents=True,exist_ok=True)
    rows=[measure(mode,args.folder/('kitchen-'+mode),7 if mode=='ref64' else 65) for mode in args.modes]
    (args.folder/'filter.json').write_text(json.dumps(rows,indent=2)+'\n')
