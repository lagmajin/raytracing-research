"""Offline comparison only. Run with bpy 4.3, OIDN and the original scene."""
import argparse
from pathlib import Path
import subprocess
import sys

import bpy
import numpy as np

sys.path.insert(0,'tools')
from pfm import read_pfm

p=argparse.ArgumentParser()
p.add_argument("--ev",type=float,default=0.0,help="additional exposure in stops")
p.add_argument("blend")
p.add_argument("oidn")
p.add_argument("--serve",action="store_true")
p.add_argument("files",nargs="*",type=Path)
args=p.parse_args()
if args.serve == bool(args.files):
    p.error('pass files or --serve')
bpy.ops.wm.open_mainfile(filepath=str(Path(args.blend).resolve()),load_ui=False,use_scripts=False)
scene=bpy.context.scene
scene.view_settings.exposure+=args.ev
scene.render.image_settings.file_format="PNG"
scene.render.image_settings.color_mode="RGB"
def requests():
    if not args.serve:
        yield from args.files
        return
    print('finish_ready',flush=True)
    for line in sys.stdin:
        yield Path(line.strip())
        print('finish_done',flush=True)


for path in requests():
    clean=path.with_name(path.stem+"-oidn.pfm")
    subprocess.run([args.oidn,"--hdr",path,"-o",clean,"-d","cpu"],check=True)
    x=read_pfm(clean,dtype=np.float32)
    h,w,_=x.shape
    image=bpy.data.images.new("linear",width=w,height=h,float_buffer=True)
    rgba=np.ones((h,w,4),dtype=np.float32)
    rgba[:,:,:3]=x[::-1]
    image.pixels.foreach_set(rgba.ravel())
    output=clean.with_suffix(".png")
    if args.ev:
        output=output.with_name(f"{output.stem}-ev{args.ev:+g}.png")
    image.save_render(str(output.resolve()),scene=scene)
    bpy.data.images.remove(image)
