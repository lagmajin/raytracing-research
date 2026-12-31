"""Non-destructive scene edits and linear-light render passes for Ray Studio."""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import os
import subprocess
import sys
import tempfile
import shutil

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from pfm import read_pfm
from render_import import prepare
from studio_profiles import PROFILES, ROUTES, needs_offline
if __package__:
    from . import resident
else:
    import resident


def vec(values):
    return ' '.join(str(float(v)) for v in values)


def unit(v):
    return v / np.linalg.norm(v)


def camera(row, orbit):
    yaw, pitch, zoom, x, y = orbit
    eye, target, up = np.array(row[1:10], float).reshape(3, 3)
    z = unit(eye - target)
    right = unit(np.cross(up, z))
    up = np.cross(z, right)
    target += np.linalg.norm(eye-target)*(right*x + up*y)
    a, b = np.radians([yaw, pitch])
    d = np.cos(b)*(np.cos(a)*z + np.sin(a)*right) + np.sin(b)*up
    distance = np.linalg.norm(np.array(row[1:4], float)-np.array(row[4:7], float))
    return ['camera', vec(target + distance*zoom*d), vec(target), vec(up), *row[10:]]


def write_sky(path, target):
    if path.suffix.lower() == '.pfm':
        shutil.copyfile(path, target)
        return
    os.environ['OPENCV_IO_ENABLE_OPENEXR'] = '1'
    import cv2
    sky = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if sky is None or sky.ndim != 3 or sky.shape[2]<3 or sky.dtype != np.float32:
        raise ValueError('Expected linear RGB HDR, EXR or PFM')
    with target.open('wb') as f:
        f.write(f'PF\n{sky.shape[1]} {sky.shape[0]}\n-1\n'.encode())
        sky[::-1, :, 2::-1].astype('<f4').tofile(f)


def catalog(scene):
    mats = {}
    for line in scene.read_text(encoding='utf-8-sig').splitlines():
        r = line.split('#')[0].split()
        if r[:1] == ['material']:
            mats[r[1]] = ' '.join(r[2:])
    return mats


@contextmanager
def edited(scene, opts, preview=False, dim=None):
    # Keep relative references and the original OBJ material bindings intact.
    with tempfile.NamedTemporaryFile(dir=scene.parent, suffix='.rt', delete=False) as file:
        dest = Path(file.name)
    lights = dest.with_suffix('.wfl')
    sky = dest.with_suffix('.pfm')
    try:
        rows = []
        for line in scene.read_text(encoding='utf-8-sig').splitlines():
            r = line.split('#')[0].split()
            if not r:
                continue
            if r[0] == 'camera' and opts['orbit'] != [0,0,1,0,0]:
                r = camera(r, opts['orbit'])
            if r[0] == 'size' and preview:
                w,h = map(int, r[1:3])
                scale = min(1,480/max(w,h))
                r = ['size',str(max(1,round(w*scale))),str(max(1,round(h*scale)))]
            if r[0] == 'material':
                if r[1] in opts['materials']:
                    r = r[:2] + opts['materials'][r[1]].split()
                if r[2]=='light' and dim == r[1]:
                    r[3:6] = [str(float(v)*.5) for v in r[3:6]]
            if opts['sky'] and r[0] in ('env','envmap'):
                continue
            rows.append(' '.join(r))
        if opts['sky']:
            write_sky(Path(opts['sky']),sky)
            rows.append(f"envmap {sky.name} {float(opts['sky_scale'])}")
        dest.write_text('\n'.join(rows)+'\n',encoding='utf8')
        if scene.with_suffix('.wfl').exists():
            lines = scene.with_suffix('.wfl').read_text().splitlines()
            for i in range(1,len(lines)):
                name = f'@{i}'
                row = lines[i].split()
                if name in opts['lights']:
                    row[12:15] = opts['lights'][name].split()
                if name == dim:
                    row[12:15] = [str(float(v)*.5) for v in row[12:15]]
                lines[i] = ' '.join(row)
            lights.write_text('\n'.join(lines)+'\n')
        yield dest
    finally:
        for p in (dest, sky, lights):
            p.unlink(missing_ok=True)


def display(rgb, ev=0, blend=None):
    if blend is not None:
        from blender_display import develop
        with tempfile.TemporaryDirectory() as folder:
            linear=Path(folder)/'linear.pfm'
            png=linear.with_suffix('.png')
            h,w,_=rgb.shape
            with linear.open('wb') as f:
                f.write(f'PF\n{w} {h}\n-1.0\n'.encode('ascii'))
                np.ascontiguousarray(rgb[::-1],dtype='<f4').tofile(f)
            develop(blend,linear,png,ev)
            with Image.open(png) as im:
                return im.convert('RGB')
    x = np.maximum(rgb,0)*2.**float(ev)
    x = x/(1+x)
    y = np.where(x<=.0031308,12.92*x,1.055*x**(1/2.4)-.055)
    return Image.fromarray(np.rint(y*255).astype(np.uint8))


def exr(path, passes):
    import OpenEXR
    channels = {}
    for name, rgb in passes.items():
        prefix = '' if name=='Beauty' else name+'.'
        for i, c in enumerate('RGB'):
            channels[prefix+c] = np.ascontiguousarray(rgb[:,:,i],dtype=np.float32)
    OpenEXR.File({},channels).write(str(path))


def run(cmd):
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding='utf8', errors='replace')
    if result.returncode:
        raise RuntimeError(result.stdout[-2400:] or f'Process exited {result.returncode}')


class Cancelled(Exception):
    """The client no longer needs this pose. Keep the resident process alive."""


def render(source, opts, emit, preview=False, session=None):
    api = opts['backend']
    spp = 1 if preview else int(opts['spp'])
    if spp<1 or spp>65536 or not -32<=float(opts['ev'])<=32:
        raise ValueError('Samples 1–65536, exposure -32 to 32')
    guides = opts['guides'] and not preview
    live = (session is not None and not needs_offline(opts,source) and api!='cpu' and opts.get('resident') and
            (preview or not (opts.get('single') or guides or opts['mix'])))
    if live:
        count = resident.batches(spp,opts['progressive'])
        batch = spp//count
        sky = Path(opts['sky']) if opts['sky'] else None
        side = source.with_suffix('.wfl')
        stat = source.stat()
        key = (opts.get("gpu_memory","original"),opts.get("profile","production"),opts.get("route","base"),source,stat.st_mtime_ns,stat.st_size,api,batch,preview,opts['depth'],
               tuple(sorted(opts['materials'].items())),tuple(sorted(opts['lights'].items())),
               sky,sky.stat().st_mtime_ns if sky else None,opts['sky_scale'],
               tuple(opts['size']),tuple(opts[k] for k in ('azimuth','elevation','key','fov')),
               side.stat().st_mtime_ns if source.suffix.lower()=='.rt' and side.exists() else None,
               opts.get('shared',True),opts.get('direct',False),opts.get('ring',False),opts.get('compute',False))

        def draw_live():
            rgb = session.draw(resident.pose(session.camera,opts['orbit']),count,
                               lambda i,image:emit('frame',(batch*i,image)),opts.get('display'))
            emit('done',{'Beauty':rgb})

        # No importer, asset copy, scene parse or proxy rebuild on pose changes.
        if session.key==key and session.camera and session.proc.poll() is None:
            try:
                draw_live()
            except Cancelled:
                raise
            except Exception:
                session.close()
                raise
            return
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if source.suffix.lower()=='.blend':
            blender = shutil.which('blender')
            script = Path(__file__).with_name('blend_export.py')
            args = [source,folder/'scene.rt']
            if blender:
                run([blender,'-b','--factory-startup','--disable-autoexec','--python-exit-code','1','-P',script,'--',*args])
            else:
                local = ROOT/'out/bevel-env/Scripts/python.exe'
                python = Path(os.environ.get('RAY_STUDIO_PYTHON',local if local.exists() else sys.executable))
                run([python,script,'--',*args])
            source = args[1]
        model = source.suffix.lower() in ('.obj','.gltf','.glb')
        scene = prepare(SimpleNamespace(scene=source, size=tuple(map(int,opts['size'])) if model else (960,540),
                        **{k:float(opts[k]) for k in ('azimuth','elevation','key','fov')}),folder)
        if not opts.get('has_proxy'):
            if __package__:
                from .viewport import proxy
            else:
                from viewport import proxy
            try:
                emit('proxy',proxy(scene))
            except (OSError,ValueError,IndexError):
                emit('proxy',None)
        mats = catalog(scene)
        side = scene.with_suffix('.wfl')
        lights = {}
        if side.exists():
            lights = {f'@{i}':' '.join(line.split()[12:15])
                      for i,line in enumerate(side.read_text().splitlines()[1:],1)}
        emit('catalog',(mats,lights))
        if not preview and (opts.get('single') or (guides and api!='cpu')):
            if guides and opts.get('single') and not side.exists():
                raise ValueError('Standard RT guide and Light Mix captures use separate layouts. Choose one.')
            if guides and opts['mix'] and not opts.get('single'):
                raise ValueError('Disable paired isolation for GPU guides')
            if session: session.close()
            with edited(scene,opts) as path:
                emit('done',resident.transport(path,folder,opts,spp,guides=guides))
            return
        if live:
            rows = scene.read_text(encoding='utf-8-sig').splitlines()
            camera_row = next((r.split() for r in rows if r.split()[:1]==['camera']),None)
            if not camera_row:
                raise ValueError('Resident rendering requires a root camera')
            try:
                with edited(scene,dict(opts,orbit=[0,0,1,0,0]),preview) as path:
                    session.begin(path,opts,key,batch)
                session.camera = camera_row
                draw_live()
            except Cancelled:
                raise
            except Exception:
                session.close()
                raise
            return
        if session: session.close()
        passes = {}
        def trace(path,count,seed=42,collect=False):
            cmd = [sys.executable, ROOT/'tools/render.py',path, folder/'frame.pfm',
                   '--backend',api,'--depth',str(opts['depth']),'--spp',str(count),'--seed',str(seed)]
            if not (collect or opts['mix']):
                if api!='cpu':
                    cmd.extend(['--gpu-memory',opts.get('gpu_memory','original')])
                profile=opts.get('profile','production')
                cmd.extend(['--profile',profile])
                fiber=opts.get('fiber_shadow','default')
                if profile=='production' and api!='cpu' and path.with_suffix('.wfl').is_file():
                    if api=='vulkan' and opts.get('gpu_schedule')=='serialized':
                        cmd.append('--serialize-gpu')
                    if api=='vulkan' and opts.get('material_kernel','original')!='original':
                        cmd.extend(['--material-kernel',opts['material_kernel']])
                    if opts.get('wave_queue') in ('packed','direct','shadow'):
                        cmd.extend(['--wave-queue',opts['wave_queue']])
                    if fiber!='default':
                        if api=='dxr' and fiber in ('obb','obb-lite'):
                            fiber+='-stable'
                        cmd.extend(['--fiber-shadow',fiber])
                    if opts.get('fiber_blas') in ('auto','spatial','density','rotate','directions','oriented2','oriented','oriented8','oriented16','oriented32','oriented64','guided','adaptive'):
                        cmd.extend(['--fiber-blas',opts['fiber_blas']])
                if profile=='custom':
                    cmd.extend(['--route',opts.get('route','base')])
            if collect:
                cmd.extend(['--guides',folder/'guide'])
            run(cmd)
            return read_pfm(folder/'frame.pfm',dtype=np.float32)
        with edited(scene,opts,preview) as path:
            done = 0
            while done < spp:
                target = min(spp,max(1,done*4)) if opts['progressive'] else spp
                # Vulkan and Studio own their sequence. Replace the previous
                # estimate instead of double-counting a repeated prefix.
                incremental = api=='cpu' and not guides and not opts['mix']
                sample = trace(path,target-done if incremental else target,42+done if incremental else 42, guides and target==spp)
                if done and incremental:
                    sample = passes['Beauty']+(sample-passes['Beauty'])*((target-done)/target)
                passes['Beauty'] = sample
                done = target
                emit('frame',(done,sample))
            if guides:
                for name in ('albedo','normal'):
                    passes[name] = read_pfm(folder/f'guide.{name}.pfm',dtype=np.float32)
        if not preview and opts['mix']:
            key = opts['mix']
            if key not in lights and not opts['materials'].get(key,mats.get(key,'')).startswith('light '):
                raise ValueError('Choose an emissive material or a Studio light')
            with edited(scene,opts,dim=key) as path:
                half = trace(path,spp)
                passes['Light'] = 2*(passes['Beauty']-half)
                passes['Rest'] = passes['Beauty']-passes['Light']
        emit('done',passes)
