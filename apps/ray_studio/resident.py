"""One GPU process per active scene/configuration, shared by successive views."""
from pathlib import Path
import mmap
import os
import struct
import uuid
from time import perf_counter
if __package__:
    from .display_schedule import DisplaySchedule
else:
    from display_schedule import DisplaySchedule
import subprocess
import tempfile
from types import SimpleNamespace
import numpy as np

from render import command, ROOT
from pfm import read_pfm


class Resident:
    def __init__(self):
        self.film = self.proc = self.tmp = self.key = self.mapping = None
        self.camera = self.compute = None
        self.visibility = (None, False, False, False)
        self.stage_ms = []
        self.stage_timing = False

    def close(self):
        if self.compute is not None:
            self.compute.close()
            self.compute = None
        if self.film is not None:
            self.snapshot.synchronize()
            self.film.close()
            self.film = self.snapshot = self.mean = None
        if self.proc:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc.stdout.close()
            self.proc = None
        if self.mapping is not None:
            self.mapping.close()
            self.mapping = None
        self.camera = None
        if self.tmp:
            self.tmp.cleanup()
            self.tmp = None
        self.key = None

    def request(self, message=None, *, queued=False):
        ring = message and self.film is not None and self.film.sync
        if ring and not queued:
            # The producer may reuse this slot only after the last CUDA read.
            for offset in range(1+message.count('\n')):
                done = self.reads[(self.serial+offset)&1]
                if done is not None and not done.done:
                    done.synchronize()
        if message and not queued:
            self.proc.stdin.write(message+'\n')
            self.proc.stdin.flush()
        logs = []
        for line in self.proc.stdout:
            if self.stage_timing and line.startswith('mesh_nee_triangles='):
                print(line.rstrip(), flush=True)
            if self.stage_timing and line.startswith('studio_stages_ms='):
                self.stage_ms.append(tuple(map(float,line.strip().split('=')[1].split(','))))
            if ' cuda_handle=' in line:
                self.ready = dict((k,int(v)) for k,v in
                                  (t.split('=',1) for t in line.split() if t.startswith('cuda_')))
            if line.startswith('view_done gpu_ms='):
                fields = dict(t.split('=',1) for t in line.split() if '=' in t)
                self.gpu_ms += float(fields['gpu_ms'])
                if self.stage_timing and 'intersect_ms' in fields:
                    self.stage_ms.append(tuple(float(fields[k]) for k in
                                               ('intersect_ms','material_ms','shadow_ms')))
                if 'shadow_fast' in fields:
                    self.shadow_steps.append((int(fields['shadow_fast']),float(fields['gpu_ms'])))
                self.raster_ms += float(fields.get('raster_ms',0))
            if line.startswith('view_error'):
                raise RuntimeError(line)
            if ring and line.startswith('film_submitted '):
                if int(line.split()[1])!=self.serial+1:
                    raise RuntimeError('Out-of-order GPU film')
                self.serial += 1
                return
            if not ring and line.strip()=='view_ready':
                return
            logs.append(line)
        raise RuntimeError('GPU session stopped\n'+''.join(logs)[-1500:])

    def begin(self,scene,opts,key,batch):
        visibility = (opts.get('visibility'), bool(opts.get('visibility_counts')), bool(opts.get('split_material')), bool(opts.get('daylight_pso')))
        timing = bool(opts.get('stage_timing'))
        if self.key==key and self.visibility==visibility and self.stage_timing==timing and self.proc and self.proc.poll() is None:
            return
        self.close()
        self.stage_timing = timing
        self.visibility = visibility
        if visibility[0] not in (None, '', 'distance', 'correct', 'both', 'early', 'neeat', 'combined',
                                 'tile', 'occlusion', 'auto', 'all') or (visibility[1] and not visibility[0]):
            raise ValueError('Invalid visibility study mode')
        self.tmp = tempfile.TemporaryDirectory()
        self.output = Path(self.tmp.name)/'live.pfm'
        self.studio = scene.with_suffix('.wfl').is_file()
        a = SimpleNamespace(scene=scene,build=None,backend=opts['backend'],guides=None,
                            gpu_memory=opts.get('gpu_memory','original'),
                            seed=42,spp=batch,depth=int(opts['depth']),
                            profile=opts.get('profile','production'),route=opts.get('route','base'))
        a.studio_timings = timing
        cmd,env = command(a,self.output,self.studio,inline=True)
        if opts.get('daylight_pso') and a.backend=='vulkan' and self.studio:
            env['RT_STUDIO_DAYLIGHT_PSO']='1'
        if opts.get('split_material'):
            if not self.studio or a.profile!='production' or a.route!='base' or opts.get('visibility'):
                raise ValueError('Split materials require the Studio production base route without visibility studies')
            env['RT_STUDIO_SPLIT_MATERIAL']='1'
        if opts.get('visibility'):
            if not self.studio or a.profile!='production' or a.route!='base':
                raise ValueError('Visibility experiments require the Studio production base route')
            env['RT_STUDIO_VISIBILITY']=opts['visibility']
            if opts.get('visibility_counts'):
                env['RT_STUDIO_VIS_COUNTS']='1'
        cmd.append('--studio-service' if self.studio else '--interactive')
        # Studio Wavefront computes primary hits itself. The standard hybrid
        # shader depends on rasterized hits, including edge ownership.
        skip_raster = (self.studio and a.profile=='balanced' and opts.get('direct')
                       and opts.get('compute'))
        if a.backend=='vulkan' and opts.get('ray_only',skip_raster):
            cmd+=['--direct-mode','full-ray','--ray-only']
        if (not self.studio and a.backend=='vulkan' and a.profile=='balanced'
                and opts.get('direct') and opts.get('compute') and opts.get('retain_raster',True)):
            env['RT_VIEW_RETAIN_RASTER']='1'
        if not self.studio and a.backend=='dxr':
            cmd.append('--compact-mesh')
        direct = os.name=='nt' and opts.get('direct',False)
        self.ready = {}
        env.pop('RT_STUDIO_CUDA_FILM',None)
        env.pop('RT_STUDIO_CUDA_RING',None)
        env.pop('RT_STUDIO_COMPUTE',None)
        if direct:
            if opts.get('compute'):
                env['RT_STUDIO_COMPUTE']='1'
            elif opts.get('ring',os.environ.get('RAY_STUDIO_RING')=='1'):
                env['RT_STUDIO_CUDA_RING']='1'
            self.serial = 0
            self.reads = [None,None]
            env['RT_STUDIO_CUDA_FILM'] = '1'
        elif os.name=='nt' and opts.get('shared',True):
            with scene.open(encoding='utf-8-sig') as file:
                size = next((r.split() for r in file if r.split()[:1]==['size']),None)
            if size:
                w,h = map(int,size[1:3])
                if w>0 and h>0 and w*h<=2**26:
                    name = 'RayStudio_'+uuid.uuid4().hex
                    try:
                        self.mapping = mmap.mmap(-1,16+w*h*16,tagname=name)
                    except OSError:
                        pass  # Let the renderer use its ordinary PFM transport.
                    else:
                        self.shape = (h,w,4)
                        struct.pack_into('<4I',self.mapping,0,0x52544731,w,h,4)
                        env['RT_STUDIO_RGBA_MAP'] = name
        self.proc = subprocess.Popen(cmd,cwd=ROOT,env=env,stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace')
        self.gpu_ms = self.raster_ms = 0.
        self.schedules = {}
        self.adaptive = a.profile=='balanced'
        self.request()
        if direct and opts.get('compute'):
            if __package__:
                from .compute_film import ComputeFilm
            else:
                from compute_film import ComputeFilm
            self.compute = ComputeFilm(self,a.backend)
        elif direct:
            try:
                import cupy as cp
                from studio_cuda_film import Film
                self.snapshot = cp.cuda.Stream(non_blocking=True)
                self.mean = cp.ElementwiseKernel(
                    'float32 prev, float32 sample, float32 n','float32 out',
                    'out = prev + (sample - prev) / n;', 'studio_update_mean',
                    options=('--fmad=false',))
                self.film = Film(self,a.backend,self.ready['cuda_width'],self.ready['cuda_height'])
            except Exception as exc:
                self.close()
                raise RuntimeError('GPU sharing unavailable. Disable GPU viewport. '+str(exc)) from exc
        self.key = key

    def draw(self,pose,count,emit,display=None):
        result = pending = None
        # Only the first pair is guaranteed free together. Consume both
        # submissions before invoking any cancellable client callback.
        pair = count>1 and self.film is not None and bool(self.film.sync)
        start = 'accumulate '+' '.join(map(str,pose))
        # Renderer-accumulated frames showed no gain from overlap on
        # either backend. Keep both schedules available for remeasurement.
        serial = os.environ.get('RAY_STUDIO_SERIAL_DISPLAY','1' if self.studio else '0')
        ahead = count>1 and self.compute is not None and serial=='0'
        schedule = None
        if (self.adaptive and count>1 and self.compute is not None
                and 'RAY_STUDIO_SERIAL_DISPLAY' not in os.environ):
            if count not in self.schedules:
                self.schedules[count] = DisplaySchedule(ahead)
            schedule = self.schedules[count]
            ahead = schedule.next_mode()
        self.ahead = ahead
        self.shadow_steps = []
        self.stage_ms.clear()
        self.gpu_ms = self.raster_ms = 0.
        began = perf_counter()
        if pair or ahead:
            start += '\ncontinue'
        for i in range(count):
            self.request('continue' if i else start,queued=(pair and i==1) or (ahead and i>0))
            if self.compute is not None:
                # view_ready covers this slot. The other slot is already
                # queued, so the producer need not wait for an IPC round trip.
                self.compute.slot = self.serial & 1
                self.serial += 1
                try:
                    self.compute.show(*display,batch=1 if self.studio else i+1)
                    result = self.compute
                    emit(i+1,result)
                except BaseException:
                    if ahead and i+1<count:
                        # Drain the reply so cancellation cannot shift the next
                        # camera sequence by one batch.
                        self.request('continue',queued=True)
                        self.serial += 1
                    raise
                if ahead and i+2<count:
                    # Present completed its fence. Refill this slot before
                    # waiting for the reply from the other one.
                    self.proc.stdin.write('continue\n')
                    self.proc.stdin.flush()
                continue
            # Older interactive backends may still write a PFM. A new process
            # always owns a fresh folder, so the file cannot be a stale frame.
            if self.film is not None:
                with self.snapshot:
                    film = self.film.acquire(self.serial,self.snapshot) if self.film.sync else self.film.array
                    rgb = film[:,:,:3]
                    if self.studio or i==0:
                        result = rgb.copy()
                    else:
                        result = self.mean(result,rgb,np.float32(i+1))
                    if self.film.sync:
                        done = self.snapshot.record()
                        self.reads[(self.serial-1)&1] = done
                if self.film.sync:
                    # Publish a completed immutable snapshot while the next
                    # native render is in flight. Always drain the final one.
                    if pending is not None:
                        previous,event = pending
                        event.synchronize()
                        emit(i,previous)
                    if i+1<count:
                        pending = result,done
                        continue
                    done.synchronize()
                else:
                    self.snapshot.synchronize()
            elif self.mapping is None or self.output.exists():
                sample = read_pfm(self.output,dtype=np.float32)
            else:
                # Detach from the shared buffer before issuing the next request.
                sample = np.ndarray(self.shape,'<f4',self.mapping,16)[:,:,:3].copy()
                if not np.isfinite(sample).all():
                    raise ValueError('Non-finite GPU preview')
            if self.film is None:
                result = sample if self.studio or i==0 else result+(sample-result)/(i+1)
            emit(i+1,result)
        if schedule:
            schedule.observe(ahead,(perf_counter()-began)*1000,self.gpu_ms)
        return result


def pose(row,orbit):
    # Match LiveView's right = cross(forward, up) convention.
    a,b,zoom,x,y = orbit
    eye,target,up = np.array(row[1:10],float).reshape(3,3)
    distance = np.linalg.norm(eye-target)
    z = (eye-target)/distance
    right = np.cross(up,z)
    right /= np.linalg.norm(right)
    up = np.cross(z,right)
    a,b = np.radians([a,b])
    if abs(b)>=1.55:
        raise ValueError('Resident pitch must be within ±88 degrees')
    d = np.cos(b)*(np.cos(a)*z+np.sin(a)*right)+np.sin(b)*up
    return [-a,-b,*(distance*(right*x+up*y+zoom*d-z))]


def batches(spp,progressive):
    if not progressive: return 1
    return next(i for i in range(min(64,max(4,spp//4),spp),0,-1) if spp%i==0)


def transport(scene,folder,opts,spp,*,guides=False):
    studio = scene.with_suffix('.wfl').exists()
    if studio and opts['backend']=='cpu':
        raise ValueError('Studio light capture requires DXR or Vulkan')
    a = SimpleNamespace(scene=scene,build=None,backend=opts['backend'],guides=None,
                        seed=42,spp=spp,depth=int(opts['depth']))
    film = folder/'transport.pfm'
    cmd,env = command(a,film,studio,inline=True)
    if guides and not studio:
        cmd.extend(['--denoise-aov',film] if a.backend=='dxr' else ['--surface-guides'])
    elif studio:
        env['RT_STUDIO_LIGHT_LAYERS']='1'
    else:
        env['RT_TRANSPORT_AOV']='mix'
    task = subprocess.run(cmd,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          text=True,errors='replace')
    if task.returncode: raise RuntimeError(task.stdout[-1800:])
    layers = {'Beauty':read_pfm(film,dtype=np.float32)}
    if guides and not studio:
        for name in ('albedo','normal'):
            layers[name] = read_pfm(str(film)+'.'+name+'.pfm',dtype=np.float32)
        return layers
    if studio:
        h,w,_ = layers['Beauty'].shape
        count = int(scene.with_suffix('.wfl').read_text().split()[0])
        stack = np.memmap(str(film)+'.layers',dtype='<f4',mode='r',shape=(count+3,h,w,4))
        summed = np.zeros_like(layers['Beauty'])
        for i in range(count):
            rgb = stack[i,:,:,:3].copy()
            layers[f'light{i+1}'] = rgb
            summed += rgb
        layers['albedo'] = stack[-2,:,:,:3].copy()
        layers['normal'] = stack[-1,:,:,:3].copy()
        layers['aov_direct'] = stack[count,:,:,:3].copy()
        layers['aov_bounced'] = summed-layers['aov_direct']
        # Diagnostic subset of remainder. Never sum it into the Light Mix twice.
        layers['indirect_emission'] = np.moveaxis(stack[-3:,:,:,3],0,-1).copy()
        layers['remainder'] = layers['Beauty']-summed
        # Transport partition independent of the explicit-light mix partition.
        layers['transport_indirect'] = layers['aov_bounced']+layers['indirect_emission']
        layers['transport_other'] = layers['remainder']-layers['indirect_emission']
        if count >= 3:
            layers['camera_emission'] = np.moveaxis(stack[:3,:,:,3],0,-1).copy()
            layers['transport_direct'] = layers['aov_direct']+layers['transport_other']-layers['camera_emission']
        return layers
    for path in sorted(folder.glob('transport.pfm.*.pfm')):
        source,lobe = path.name[len('transport.pfm.'):-4].split('.')
        rgb = read_pfm(path,dtype=np.float32)
        for name in (source,'aov_'+lobe):
            if name in layers: layers[name] += rgb
            else: layers[name] = rgb.copy()
    if 'environment' not in layers:
        raise RuntimeError('Missing transport layers')
    return layers
