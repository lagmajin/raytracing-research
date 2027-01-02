"""Compare a single area light or distant sun. Output EXR is overwritten for each case."""
import sys
from pathlib import Path
import bpy

scene, output, name, python, *cases = sys.argv[1:]
bpy.ops.wm.open_mainfile(filepath=str(Path(scene).resolve()),load_ui=False,use_scripts=False)
prefs=bpy.context.preferences.addons['cycles'].preferences
prefs.compute_device_type='OPTIX'
prefs.get_devices()
for dev in prefs.devices:
    dev.use=dev.type=='OPTIX'
if not any(dev.use for dev in prefs.devices):
    raise RuntimeError('OptiX required')
s=bpy.context.scene
s.render.engine='CYCLES'
s.cycles.device='GPU'
s.cycles.samples=32
s.cycles.max_bounces=5
s.cycles.use_adaptive_sampling=False
s.cycles.use_denoising=False
s.render.resolution_x=1920
s.render.resolution_y=1080
s.render.resolution_percentage=100
s.render.pixel_aspect_x=s.render.pixel_aspect_y=1
s.render.use_border=s.render.use_compositing=s.render.use_sequencer=False
s.render.image_settings.file_format='OPEN_EXR_MULTILAYER'
s.render.image_settings.color_depth='32'
s.render.filepath=str(Path(output).resolve())
import subprocess
from mathutils import Matrix
import math

obj = bpy.data.objects[name]
lamp = obj.data
if lamp.type not in ('AREA','SUN'):
    raise ValueError('Expected an area light or sun')
for layer in s.view_layers:
    layer.lightgroups.add(name='Target')
obj.lightgroup = 'Target'
matrix = obj.matrix_world.copy()
power, shadow, mis = lamp.energy, lamp.use_shadow, lamp.cycles.use_multiple_importance_sampling
direct, indirect = s.cycles.sample_clamp_direct, s.cycles.sample_clamp_indirect
print('MEASURE source', power, shadow, mis, direct, indirect, flush=True)
variants = ('base', 'unlimited', 'flip', 'shadow', 'mis', 'half', 'tree', 'half_unlimited')
if lamp.type=='SUN':
    variants=('base','mis','indirect_off','mis_indirect_off')
for case in cases or variants:
    if case not in variants:
        raise ValueError(case)
    unlimited = case in ('unlimited', 'half_unlimited')
    s.cycles.use_light_tree = case == 'tree'
    s.cycles.sample_clamp_direct = 0 if unlimited else direct
    s.cycles.sample_clamp_indirect = 0 if unlimited or case.endswith('indirect_off') else indirect
    lamp.energy = power * (0.5 if case.startswith('half') else 1)
    lamp.use_shadow = not shadow if case == 'shadow' else shadow
    lamp.cycles.use_multiple_importance_sampling = not mis if case in ('mis','mis_indirect_off') else mis
    obj.matrix_world = matrix @ Matrix.Rotation(math.pi, 4, 'X') if case == 'flip' else matrix
    bpy.ops.render.render(write_still=True)
    subprocess.run([python, '-c', """
import OpenEXR, sys
f = OpenEXR.File(sys.argv[1])
for k, v in f.channels().items():
    if 'Combined' in k:
        y = v.pixels[:,:,:3] @ [.2126,.7152,.0722]
        print('MEASURE',sys.argv[2],k,y.mean(),y.max(),(y>0).mean(),'upper_right_quarter',y[:y.shape[0]//4,3*y.shape[1]//4:].mean())
""", s.render.filepath, case], check=True)
