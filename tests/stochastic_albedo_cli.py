"""Compare experimental stochastic texture lookup with trilinear averaging."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def render(exe, folder, name, scene, extra=(), spp=65536, ok=True):
    source=folder/(name+'.rt'); output=folder/(name+'.pfm')
    source.write_text(scene)
    p=subprocess.run([str(exe),str(source),str(output),str(spp),'1399','2',*extra],capture_output=True,text=True)
    assert (p.returncode==0)==ok,p.stderr
    return output.read_bytes() if ok else p.stderr


def main():
    exe=Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        # PFM is bottom-row first. All texels are in linear RGB.
        (folder/'map.pfm').write_bytes(b'PF\n2 2\n-1.0\n'+struct.pack('<12f',.1,.2,.3,.8,.1,.2,.4,.9,.1,.9,.6,.8))
        common='size 1 1\ncamera 0 0 4 0 0 0 0 1 0 10\nmaterial base diffuse .8 .8 .8\nquad base -10 -10 0 20 0 0 0 20 0\nenv 1 1 1\n'
        scene=common+'albedo-map base map.pfm\n'
        ref=struct.unpack('<3f',render(exe,folder,'baseline',scene)[-12:])
        approx=struct.unpack('<3f',render(exe,folder,'sampled',scene,('--stochastic-albedo',))[-12:])
        assert max(abs(x-y) for x,y in zip(ref,approx))<.012,(ref,approx)
        assert render(exe,folder,'no-map',common,spp=8)==render(exe,folder,'no-map-random',common,('--stochastic-albedo',),8)
        for extra in (('--env-nee',),('--path-sobol',),('--edge-pilot','4')):
            message=render(exe,folder,'incompatible',scene,('--stochastic-albedo',*extra),1,False)
            assert '--stochastic-albedo' in message


if __name__=='__main__': main()
