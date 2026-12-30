"""Collect Kitchen SASS and frame counters separately from the timed motion run."""
import argparse
import os
from pathlib import Path
from live_temporal import command
from room_ngfx import capture,dest

parser=argparse.ArgumentParser()
parser.add_argument('api',choices=['dxr','vulkan'])
parser.add_argument('binary',type=Path)
parser.add_argument('--compact-ids',action='store_true')
parser.add_argument('--ada-set',type=int,choices=[0,1,2])
args=parser.parse_args()
dest.mkdir(parents=True,exist_ok=True)
ng=max((Path(os.environ['ProgramFiles'])/'NVIDIA Corporation').glob('Nsight Graphics */host/*/ngfx.exe'))
room=Path('out/interiors/kitchen')
build=Path('build-hybrid-preview-'+args.api)
if args.api=='dxr':
    if args.compact_ids:
        parser.error('compact IDs requires SPIR-V')
    c=[build/'Release/rt_dxr.exe',room/'kitchen.rt',dest/'profile.pfm','2','42','4',
       '--compact-mesh','--no-stats','--transport-policy','--resident','100','--mis-shader',args.binary]
else:
    c=command('vulkan',build,room,dest/'profile.pfm','--mis')
    c[7]=args.binary
    c[c.index('--area-samples')+1]='4'
    c[c.index('--indirect-samples')+1]='2'
    c+=['--direct-mode','full-ray','--timing-batches','40','--resident-frames','2']
capture(c,ng,'motion-'+args.binary.stem,args.compact_ids,args.ada_set)
