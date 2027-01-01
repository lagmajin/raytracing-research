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
parser.add_argument('--linear',action='store_true',help='Undenoised scene-linear RGB EXR with full float channels')
parser.add_argument('--depth',type=int)
parser.add_argument('--light-tree',action=argparse.BooleanOptionalAction,default=None,
                    help='Override Cycles light selection for an explicit A/B comparison')
parser.add_argument('--passes',action='store_true',help='raw multilayer EXR for transport comparison')
parser.add_argument('--light-groups',type=Path,metavar='WFL',
                    help='with --passes, label each unambiguous Studio lamp for diagnosis')
args=parser.parse_args()
if args.light_groups and not args.passes:
    parser.error('--light-groups requires --passes')
if args.linear and (args.passes or args.output.suffix.lower()!='.exr'):
    parser.error('--linear requires a single-layer EXR output')
if args.passes and args.output.suffix.lower()!='.exr':
    parser.error('--passes requires an EXR output')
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
if args.light_tree is not None:
    s.cycles.use_light_tree=args.light_tree
s.cycles.use_adaptive_sampling=False
s.cycles.use_denoising=True
s.cycles.denoiser='OPTIX'
if args.depth is not None:
    s.cycles.max_bounces=args.depth
s.render.resolution_x=1920
s.render.resolution_y=1080
s.render.resolution_percentage=100
s.render.pixel_aspect_x=s.render.pixel_aspect_y=1
s.render.use_border=False
s.render.image_settings.file_format='PNG'
s.render.image_settings.color_mode='RGB'
if args.linear:
    s.cycles.use_denoising=False
    s.render.use_compositing=False
    s.render.use_sequencer=False
    s.render.image_settings.file_format='OPEN_EXR'
    s.render.image_settings.color_depth='32'
    s.render.image_settings.color_mode='RGB'
if args.passes:
    s.cycles.use_denoising=False
    s.cycles.max_bounces=args.depth if args.depth is not None else 4
    s.render.use_compositing=False
    s.render.use_sequencer=False
    s.render.image_settings.file_format='OPEN_EXR_MULTILAYER'
    s.render.image_settings.color_depth='32'
    s.render.image_settings.exr_codec='ZIP'
    for layer in s.view_layers:
        for key in ('diffuse','glossy','transmission'):
            for prop in ('direct','indirect','color'):
                setattr(layer,'use_pass_'+key+'_'+prop,True)
        layer.use_pass_emit=True
        layer.use_pass_environment=True
args.output.parent.mkdir(parents=True,exist_ok=True)
s.render.filepath=str(args.output.resolve())
if args.light_groups:
    from blender_light_groups import assign
    assign(s,bpy.context.evaluated_depsgraph_get(),args.light_groups)
start=time.perf_counter()
bpy.ops.render.render(write_still=True)
info=dict(blender=bpy.app.version_string,devices=devices,samples=s.cycles.samples,
          light_tree=s.cycles.use_light_tree,
          bounces=s.cycles.max_bounces,denoiser=s.cycles.denoiser if s.cycles.use_denoising else None,frame=s.frame_current,
          render_and_write_s=time.perf_counter()-start)
args.output.with_suffix('.json').write_text(json.dumps(info,indent=2)+'\n')
print(info)
