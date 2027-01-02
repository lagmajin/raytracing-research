"""Use Blender's OCIO configuration, view, look and RGB curves for linear beauty."""
from pathlib import Path
import os
import shutil
import subprocess
import sys


def run_blender(script, *args):
    root=Path(__file__).resolve().parents[1]
    local=root/'out/bevel-env/Scripts/python.exe'
    python=os.environ.get('RAY_STUDIO_PYTHON')
    blender=os.environ.get('BLENDER') or shutil.which('blender')
    if python or local.exists() or not blender:
        cmd=[python or (local if local.exists() else sys.executable),script]
    else:
        cmd=[blender,'-b','--factory-startup','--disable-autoexec','--python-exit-code','1','-P',script]
    subprocess.run([*cmd,'--',*args],check=True)


def develop(blend, film, output, ev=0):
    run_blender(Path(__file__).resolve(),Path(blend).resolve(),Path(film).resolve(),
                Path(output).resolve(),str(ev))


def export_studio(blend, dest, size=None, *, analytic_lights=False, emissive_surfaces=False, sample_clamp=None, window_guide=False, layered_color=False, layered_detail=False,
                  film_filter=False, share_maps=False, filter_displaced_color=False, constant_tiles=False, ggx_mix_bump=False,
                  pack_attributes=False, stratify_gloss=False, local_panel=False, boost_gloss=False, fine_normals=False):
    script=Path(__file__).resolve().parents[1]/'experiments/renderer-performance/blender_geometry.py'
    flags=['--film-size',*map(str,size)] if size else []
    if film_filter:
        flags.append('--studio-film-filter')
    if local_panel:
        flags.append('--studio-local-panel')
    if pack_attributes:
        flags.append('--studio-pack-attributes')
    if fine_normals:
        flags.append('--studio-fine-mix-normals')
    if boost_gloss:
        flags.append(f'--studio-boost-gloss-{boost_gloss}x' if boost_gloss in (8,16) else '--studio-boost-gloss')
    if stratify_gloss:
        flags.append('--studio-stratify-gloss')
    if ggx_mix_bump:
        flags.append('--studio-ggx-mix-bump')
    if constant_tiles:
        flags.append('--studio-constant-tiles')
    if share_maps:
        flags.append('--studio-share-maps')
    if filter_displaced_color:
        flags.append('--studio-filter-displaced-color')
    if analytic_lights:
        flags.append('--studio-analytic-lights')
    if layered_detail:
        flags.extend(['--studio-layered-detail','--studio-beckmann'])
    if layered_color:
        flags.append('--studio-layered-color')
    if window_guide:
        flags.append('--studio-window-guide')
    if sample_clamp is not None:
        flags.append('--studio-sample-clamp' if sample_clamp else '--no-studio-sample-clamp')
    if emissive_surfaces:
        flags.append('--studio-emissive-surfaces')
    ribbons=dest.with_name(dest.stem+'-ribbons.rt')
    run_blender(script,blend,ribbons,'--studio','--studio-hair','--studio-glass-normal',*flags)
    # Native procedural AABBs consume one axis/radius record per segment,
    # not the paired triangles produced by the Blender ribbon exporter.
    subprocess.run([sys.executable,script.with_name('studio_tubes.py'),ribbons,dest,'--native'],check=True)


def save(scene, rgb, output):
    import bpy
    import numpy as np
    h,w,_=rgb.shape
    image=bpy.data.images.new('Scene linear beauty',width=w,height=h,float_buffer=True)
    try:
        rgba=np.ones((h,w,4),dtype=np.float32)
        rgba[:,:,:3]=rgb[::-1]
        image.pixels.foreach_set(rgba.ravel())
        settings=scene.render.image_settings
        settings.file_format='PNG'
        settings.color_mode='RGB'
        settings.color_depth='8'
        image.save_render(str(Path(output).resolve()),scene=scene)
    finally:
        bpy.data.images.remove(image)


if __name__=='__main__':
    import bpy
    import numpy as np
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from pfm import read_pfm
    blend,film,output,ev=sys.argv[sys.argv.index('--')+1:]
    bpy.ops.wm.open_mainfile(filepath=blend,load_ui=False,use_scripts=False)
    scene=bpy.context.scene
    view=scene.view_settings
    view.exposure+=float(ev)
    print('OCIO',scene.display_settings.display_device,view.view_transform,view.look,
          view.exposure,view.gamma,'curves',view.use_curve_mapping)
    save(scene,read_pfm(Path(film),dtype=np.float32),output)
