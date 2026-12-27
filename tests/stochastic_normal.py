"""Compare stochastic normal shading to a weighted constant-normal reference."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def write_map(path,values,width,height):
    pixels=[c for value in values for c in value]
    path.write_bytes(f'PF\n{width} {height}\n-1.0\n'.encode('ascii')+
                     struct.pack('<'+str(len(pixels))+'f',*pixels))


def render(exe,folder,scene,name,spp,dxr,extra=(),success=True):
    source=folder/(name+'.rt'); output=folder/(name+'.pfm')
    source.write_text(scene,encoding='ascii')
    flags=['--camera-iid']
    if dxr: flags+=['--no-stats','--static-no-stats']
    p=subprocess.run([str(exe),str(source),str(output),str(spp),'3179','2',*flags,*extra],
                     capture_output=True,text=True)
    if not success:
        assert p.returncode and '--stochastic-normal' in p.stderr,p.stderr
        return
    if p.returncode: raise RuntimeError(p.stderr)
    data=output.read_bytes().split(b'\n',3)[3]
    return struct.unpack('<3f',data),json.loads(Path(str(output)+'.json').read_text())


def main():
    exe=Path(sys.argv[1]).resolve(); dxr='--dxr' in sys.argv[2:]
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        # Each encoded tangent-space vector has unit length after decoding.
        normals=[(.2,.5,.9),(.8,.5,.9),(.5,.2,.9),(.5,.8,.9)]
        write_map(d/'four.pfm',normals,2,2)
        for i,n in enumerate(normals): write_map(d/f'n{i}.pfm',[n],1,1)
        scene=('size 1 1\ncamera 0 0 4 0 0 0 0 1 0 .001\n'
               'material base ggx .8 .8 .8 .3\nmaterial lamp light 5 5 5\n'
               'quad base -10 -10 0 20 0 0 0 20 0\n'
               'quad lamp .8 .25 2 .5 0 0 0 -.5 0\nenv .02 .02 .02\n')
        spp=65536
        constant=[]
        for i in range(4):
            image,_=render(exe,d,scene+f'normal-map n{i}.pfm\n',f'constant{i}',spp,dxr)
            constant.append(image)
        target=tuple(sum(v[c] for v in constant)/4 for c in range(3))
        sampled,meta=render(exe,d,scene+'normal-map four.pfm\n','sampled',spp,dxr,('--stochastic-normal',))
        filtered,_=render(exe,d,scene+'normal-map four.pfm\n','filtered',spp,dxr)
        assert meta['stochastic_normal'] is True
        assert max(abs(a-b) for a,b in zip(target,sampled))<.002,(target,sampled,filtered)
        # The nonlinear result should differ from normalizing the averaged map.
        assert max(abs(a-b) for a,b in zip(target,filtered))>.001,(target,filtered)
        combinedScene=scene+'normal-map four.pfm\nalbedo-map base four.pfm\n'
        _,combinedMeta=render(exe,d,combinedScene,'combined',32,dxr,
                              ('--stochastic-albedo','--stochastic-normal'))
        assert combinedMeta['stochastic_albedo'] is True and combinedMeta['stochastic_normal'] is True
        print(('DXR' if dxr else 'CPU'),'filtered=',filtered,'stochastic=',sampled,'four-normal reference=',target)


if __name__=='__main__': main()
