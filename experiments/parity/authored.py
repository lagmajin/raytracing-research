"""Serial 1080p native-reference and converted-scene comparison. Run from repository root."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

root = Path('out/authored')
perf = Path('experiments/renderer-performance')
sources = {'kitchen':'out/interiors/kitchen/scene_v3.xml',
           'classroom':'out/classroom/main.blend', 'junkshop':'out/junk-data/junkshop/main.blend'}


def native(name, spp, output):
    seed = 113 if spp > 16 else 42
    if name == 'kitchen':
        import mitsuba as mi
        mi.set_variant('cuda_ad_rgb')
        scene = mi.load_file(sources[name], resx=1920, resy=1080, max_depth=5)
        mi.Bitmap(mi.render(scene, spp=spp, seed=seed)).write(str(output))
        return
    import bpy
    bpy.ops.wm.open_mainfile(filepath=str(Path(sources[name]).resolve()), use_scripts=False)
    s = bpy.context.scene
    prefs = bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type = 'OPTIX'
    prefs.get_devices()
    for device in prefs.devices:
        device.use = device.type == 'OPTIX'
    assert any(d.use for d in prefs.devices)
    s.render.engine = 'CYCLES'
    s.cycles.device = 'GPU'
    s.cycles.samples = spp
    s.cycles.seed = seed
    s.cycles.max_bounces = 4
    s.cycles.use_denoising = False
    s.cycles.use_adaptive_sampling = False
    s.render.resolution_x, s.render.resolution_y = 1920,1080
    s.render.resolution_percentage = 100
    s.render.use_border = s.render.use_compositing = s.render.use_sequencer = False
    s.render.image_settings.file_format = 'OPEN_EXR'
    s.render.image_settings.color_depth = '32'
    s.render.image_settings.color_mode = 'RGB'
    s.render.filepath = str(output.resolve())
    bpy.ops.render.render(write_still=True)


def job(name, kind):
    if kind != 'custom':
        args = [name, '128' if kind == 'ref' else '16', root/f'{name}-{kind}.exr']
        if name == 'kitchen':
            return [os.environ['MITSUBA_PY'],__file__,'--native',*args]
        return [os.environ['BLENDER'],'-b','-Y','--python-exit-code','1','-P',__file__,'--','--native',*args]
    target = root/f'{name}-custom.pfm'
    if name == 'kitchen':
        return ['build-hybrid-preview-dxr/Release/rt_dxr.exe','out/interiors/kitchen/kitchen.rt',
                target,'16','42','5','--compact-mesh','--no-stats'] + (['--pipeline-setup'] if os.getenv('RT_FAST_LOAD') else [])
    if name == 'classroom':
        return [sys.executable,perf/'classroom_vk.py','out/classroom/fixture.rt',target.with_suffix('.png'),
                '--standard','--timing-batches','1','--frames','16','--bounces','4','--resolve','box']
    sys.path.insert(0,str(perf))
    from studio_auto import studio_command
    return studio_command('vulkan',Path('out/interiors/studio/normal.rt'),target,'wave',16)


def run(name):
    timings = {'native':[], 'custom':[], 'ref':[]}
    env = {k:v for k,v in os.environ.items() if not k.startswith('RT_STUDIO_')}
    if name == 'junkshop':
        env.update(RT_STUDIO_NATIVE='1',RT_STUDIO_INDIRECT='1',RT_STUDIO_LUT='1',
                   RT_STUDIO_GLASS='1',RT_STUDIO_NORMAL='1',RT_STUDIO_NTC='quality')
    for kind in ('ref','native','custom','custom','native','native','custom'):
        cmd = job(name,kind)
        with (root/f'{name}-{kind}-{len(timings[kind])}.log').open('w') as log:
            start = time.perf_counter()
            subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
            timings[kind].append(round(time.perf_counter()-start,4))
        print(name,kind,timings[kind],flush=True)
    (root/f'{name}.json').write_text(json.dumps(timings))


if __name__ == '__main__':
    if '--native' in sys.argv:
        native(sys.argv[-3],int(sys.argv[-2]),Path(sys.argv[-1]))
    else:
        root.mkdir(parents=True,exist_ok=True)
        for name in sys.argv[1:] or sources:
            run(name)
