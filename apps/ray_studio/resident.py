"""One GPU process per active scene/configuration, shared by successive views."""
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import numpy as np

from render import command, ROOT
from pfm import read_pfm


class Resident:
    def __init__(self):
        self.proc = self.tmp = self.key = None

    def close(self):
        if self.proc:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc.stdout.close()
            self.proc = None
        if self.tmp:
            self.tmp.cleanup()
            self.tmp = None
        self.key = None

    def request(self, message=None):
        if message:
            print(message,file=self.proc.stdin,flush=True)
        logs = []
        for line in self.proc.stdout:
            if line.startswith('view_error'):
                raise RuntimeError(line)
            if line.strip()=='view_ready':
                return
            logs.append(line)
        raise RuntimeError('GPU session stopped\n'+''.join(logs)[-1500:])

    def begin(self,scene,opts,key,batch):
        if self.key==key and self.proc and self.proc.poll() is None:
            return
        self.close()
        self.tmp = tempfile.TemporaryDirectory()
        self.output = Path(self.tmp.name)/'live.pfm'
        self.studio = scene.with_suffix('.wfl').is_file()
        a = SimpleNamespace(scene=scene,build=None,backend=opts['backend'],guides=None,
                            seed=42,spp=batch,depth=int(opts['depth']))
        cmd,env = command(a,self.output,self.studio,inline=True)
        cmd.append('--studio-service' if self.studio else '--interactive')
        if not self.studio and a.backend=='dxr':
            cmd.append('--compact-mesh')
        self.proc = subprocess.Popen(cmd,cwd=ROOT,env=env,stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace')
        self.request()
        self.key = key

    def draw(self,pose,count,emit):
        result = None
        for i in range(count):
            self.request('continue' if i else 'accumulate '+' '.join(map(str,pose)))
            sample = read_pfm(self.output,dtype=np.float32)
            if self.studio or i==0:
                result = sample
            else:
                result = result+(sample-result)/(i+1)
            emit(i+1,result)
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
        layers['remainder'] = layers['Beauty']-summed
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
