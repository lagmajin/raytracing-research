"""Render the Classroom geometry proxy as 32 spp in the Vulkan room shader."""
import argparse
from pathlib import Path
from PIL import Image
import subprocess
from live_indirect import command, read_pfm, display

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('scene',type=Path)
parser.add_argument('output',type=Path)
parser.add_argument('--oidn',type=Path,help='optional oidnDenoise executable')
parser.add_argument('--device',choices=('cpu','cuda','default'),default='cpu')
parser.add_argument('--gpu-nodes',action='store_true')
parser.add_argument('--resolve',choices=('box','quick','cuda'))
parser.add_argument('--bounces',type=int,choices=range(1,9),default=4)
parser.add_argument('--frames',type=int,default=32)
parser.add_argument('--standard',action='store_true',help='Blender Standard sRGB, exposure 0, gamma 1')
parser.add_argument('--visible-coat',action='store_true',help='VNDF and filtered indirect nodes')
parser.add_argument('--adaptive-grain',action='store_true',help='visible coat with wood direction and indirect roulette')
args=parser.parse_args()
if args.adaptive_grain:
    args.visible_coat=True
if args.visible_coat and not args.gpu_nodes:
    parser.error('--visible-coat requires --gpu-nodes')


def encode(rgb):
    if not args.standard:
        return display(rgb)
    import numpy as np
    x=np.clip(rgb,0,1)
    return np.rint(255*np.where(x<=.0031308,x*12.92,1.055*x**(1/2.4)-.055)).astype('uint8')

build=Path('build-hybrid-preview-vulkan')
args.output.parent.mkdir(parents=True,exist_ok=True)
pfm=args.output.with_suffix('.pfm')
cmd=command('vulkan',build,args.scene.parent,pfm,'--local-scene')
cmd[1]=args.scene
if args.bounces>4 and not args.resolve:
    parser.error('deep walks require --resolve')
cmd[cmd.index('--indirect-bounces')+1]=str(args.bounces)
cmd[7]=build/'cuts/roomdense.spv'
if args.gpu_nodes:
    if not args.resolve:
        parser.error('--gpu-nodes requires --resolve')
    cmd[7]=build/'cuts'/('roomgrain.spv' if args.adaptive_grain else 'roomvisible.spv' if args.visible_coat else 'roomnodes.spv')
    cmd+=['--room-nodes',args.scene.with_suffix('.nodes')]
cmd[cmd.index('--area-samples')+1]='2'
cmd+=['--gpu-mean','--resident-frames',str(args.frames),'--direct-mode','full-ray','--mis',
      '--shadow-segment','offset-origin','--ray-only','--packed-vertices',
      '--triangle-positions','vertex-buffer','--timing-batches','5']
if args.resolve:
    if args.oidn:
        parser.error('choose resident resolve or offline OIDN')
    cmd+=['--room-resolve',build/'cuts/resolve.spv',args.resolve]
subprocess.run(cmd,check=True)
Image.fromarray(encode(read_pfm(pfm))).save(args.output)
if args.oidn:
    clean=pfm.with_name(pfm.stem+'-clean.pfm')
    subprocess.run([args.oidn,'--hdr',pfm,'-o',clean,'-d',args.device],check=True)
    Image.fromarray(encode(read_pfm(clean))).save(clean.with_suffix('.png'))
