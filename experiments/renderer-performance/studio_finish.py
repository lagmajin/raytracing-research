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
p.add_argument("blend")
p.add_argument("oidn")
p.add_argument("files",nargs="+",type=Path)
args=p.parse_args()
bpy.ops.wm.open_mainfile(filepath=str(Path(args.blend).resolve()),load_ui=False,use_scripts=False)
scene=bpy.context.scene
scene.render.image_settings.file_format="PNG"
scene.render.image_settings.color_mode="RGB"
for path in args.files:
    clean=path.with_name(path.stem+"-oidn.pfm")
    subprocess.run([args.oidn,"--hdr",path,"-o",clean,"-d","cpu"],check=True)
    x=read_pfm(clean,dtype=np.float32)
    h,w,_=x.shape
    image=bpy.data.images.new("linear",width=w,height=h,float_buffer=True)
    rgba=np.ones((h,w,4),dtype=np.float32)
    rgba[:,:,:3]=x[::-1]
    image.pixels.foreach_set(rgba.ravel())
    image.save_render(str(clean.with_suffix(".png").resolve()),scene=scene)
    bpy.data.images.remove(image)
