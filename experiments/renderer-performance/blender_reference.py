"""Render a trusted Blender benchmark .blend in standalone bpy. No score upload."""
import argparse
import json
from pathlib import Path
import time
import bpy

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('scene',type=Path)
parser.add_argument('output',type=Path)
parser.add_argument('--samples',type=int,default=64)
args=parser.parse_args()
if args.samples<1:
    parser.error('positive sample count required')
bpy.ops.wm.open_mainfile(filepath=str(args.scene.resolve()),load_ui=False,use_scripts=False)
prefs=bpy.context.preferences.addons['cycles'].preferences
prefs.compute_device_type='OPTIX'
prefs.get_devices()
for d in prefs.devices:
    d.use=d.type=='OPTIX'
devices=[d.name for d in prefs.devices if d.use]
if not devices:
    raise RuntimeError('OptiX device required')
s=bpy.context.scene
s.render.engine='CYCLES'
s.cycles.device='GPU'
s.cycles.samples=args.samples
s.cycles.use_adaptive_sampling=False
s.cycles.use_denoising=True
s.cycles.denoiser='OPTIX'
s.render.resolution_x=1920
s.render.resolution_y=1080
s.render.resolution_percentage=100
s.render.use_border=False
s.render.image_settings.file_format='PNG'
s.render.image_settings.color_mode='RGB'
args.output.parent.mkdir(parents=True,exist_ok=True)
s.render.filepath=str(args.output.resolve())
start=time.perf_counter()
bpy.ops.render.render(write_still=True)
info=dict(blender=bpy.app.version_string,devices=devices,samples=s.cycles.samples,
          bounces=s.cycles.max_bounces,denoiser=s.cycles.denoiser,frame=s.frame_current,
          render_and_write_s=time.perf_counter()-start)
args.output.with_suffix('.json').write_text(json.dumps(info,indent=2)+'\n')
print(info)
