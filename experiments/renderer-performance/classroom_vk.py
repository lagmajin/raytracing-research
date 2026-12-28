"""Render the Classroom geometry proxy as 32 spp in the Vulkan room shader."""
import argparse
from pathlib import Path
from PIL import Image
import subprocess
from live_indirect import command, read_pfm, display

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('scene',type=Path)
parser.add_argument('output',type=Path)
parser.add_argument('--oidn',type=Path,help='optional oidnDenoise CPU executable')
parser.add_argument('--frames',type=int,default=32)
args=parser.parse_args()
build=Path('build-hybrid-preview-vulkan')
args.output.parent.mkdir(parents=True,exist_ok=True)
pfm=args.output.with_suffix('.pfm')
cmd=command('vulkan',build,args.scene.parent,pfm,'--local-scene')
cmd[1]=args.scene
cmd[7]=build/'cuts/roomdense.spv'
cmd[cmd.index('--area-samples')+1]='2'
cmd+=['--gpu-mean','--resident-frames',str(args.frames),'--direct-mode','full-ray','--mis',
      '--shadow-segment','offset-origin','--ray-only','--packed-vertices',
      '--triangle-positions','vertex-buffer','--timing-batches','5']
subprocess.run(cmd,check=True)
Image.fromarray(display(read_pfm(pfm))).save(args.output)
if args.oidn:
    clean=pfm.with_name(pfm.stem+'-clean.pfm')
    subprocess.run([args.oidn,'--hdr',pfm,'-o',clean,'-d','cpu'],check=True)
    Image.fromarray(display(read_pfm(clean))).save(clean.with_suffix('.png'))
