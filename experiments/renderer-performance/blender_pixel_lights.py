"""Probe individual Blender lights at one pixel with a small Cycles border."""
import argparse
from pathlib import Path
import tempfile

import bpy
import numpy as np

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('scene',type=Path)
parser.add_argument('x',type=int)
parser.add_argument('y',type=int)
parser.add_argument('--size',type=int,nargs=2,default=(1920,1080))
parser.add_argument('--samples',type=int,default=256)
args=parser.parse_args()
w,h=args.size
x,y=args.x,args.y
if not (0<=x<w and 0<=y<h and args.samples>0):
    parser.error('Expected an in-frame pixel and positive sample count')
bpy.ops.wm.open_mainfile(filepath=str(args.scene.resolve()),load_ui=False,use_scripts=False)
s=bpy.context.scene
r=s.render
r.engine='CYCLES'
r.resolution_x,r.resolution_y=w,h
r.resolution_percentage=100
r.use_border=r.use_crop_to_border=True
left,right=max(0,x-4),min(w,x+10)
top,bottom=max(0,y-5),min(h,y+8)
r.border_min_x,r.border_max_x=left/w,right/w
r.border_min_y,r.border_max_y=1-bottom/h,1-top/h
s.cycles.samples=args.samples
s.cycles.use_adaptive_sampling=s.cycles.use_denoising=False
s.cycles.device='CPU'
r.image_settings.file_format='OPEN_EXR'
r.image_settings.color_depth='32'
r.use_compositing=False
r.use_sequencer=False
r.use_stamp=False
with tempfile.TemporaryDirectory() as tmp:
    r.filepath=str(Path(tmp)/'pixel.exr')
    def draw(label):
        bpy.ops.render.render(write_still=True)
        image=bpy.data.images.load(r.filepath,check_existing=False)
        try:
            assert tuple(image.size)==(right-left,bottom-top)
            rgb=np.array(image.pixels[:]).reshape(bottom-top,right-left,4)[::-1,:,:3]
            print('linear RGB mean',label,rgb[y-top,x-left].mean(),flush=True)
        finally:
            bpy.data.images.remove(image)
    draw('all')
    for obj in s.objects:
        if obj.type=='LIGHT' and not obj.hide_render:
            obj.hide_render=True
            try:
                draw('without '+obj.name)
            finally:
                obj.hide_render=False
    s.cycles.max_bounces=1
    draw('one bounce')
