"""Measure nonzero one-sample light-group frequencies, not raw Cycles picks."""
import sys
from pathlib import Path
import bpy

scene, output = sys.argv[1:]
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
s.cycles.samples=1
s.cycles.max_bounces=0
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
groups={}
for inst in bpy.context.evaluated_depsgraph_get().object_instances:
    obj=inst.object
    if obj.type=='LIGHT' and not obj.hide_render and inst.show_self:
        original=obj.original
        groups[original]=groups.get(original,0)+1
for i,(obj,count) in enumerate(groups.items()):
    name=f'Probe{i}'
    for layer in s.view_layers:
        layer.lightgroups.add(name=name)
    obj.lightgroup=name
    print('GROUP',name,obj.name,count,flush=True)
for tree in (False,True):
    s.cycles.use_light_tree=tree
    s.render.filepath=str(Path(output).resolve().with_suffix(f'.{int(tree)}.exr'))
    bpy.ops.render.render(write_still=True)
