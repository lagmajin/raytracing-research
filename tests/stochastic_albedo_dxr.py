"""Check the experimental DXR point draw against filtered GPU references."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def render(exe,root,name,scene,spp,extra=(),expect_success=True):
    source=root/(name+'.rt')
    output=root/(name+'.pfm')
    source.write_text(scene,encoding='ascii')
    args=[str(exe),str(source),str(output),str(spp),'1823','2',
          '--no-stats','--static-no-stats','--camera-iid',*extra]
    process=subprocess.run(args,capture_output=True,text=True)
    if expect_success:
        if process.returncode: raise RuntimeError(process.stderr)
        metadata=json.loads(Path(str(output)+'.json').read_text())
        payload=output.read_bytes().split(b'\n',3)[3]
        return struct.unpack('<'+str(len(payload)//4)+'f',payload),metadata
    if process.returncode==0 or '--stochastic-albedo' not in process.stderr:
        raise RuntimeError('unsupported combination did not fail clearly: '+process.stderr)


def main():
    exe=Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        (folder/'color.pfm').write_bytes(b'PF\n2 2\n-1.0\n'+
            struct.pack('<12f',.1,.2,.3,.8,.1,.2,.4,.9,.1,.9,.6,.8))
        (folder/'constant.pfm').write_bytes(b'PF\n1 1\n-1.0\n'+struct.pack('<3f',.2,.4,.7))
        common=('size 1 1\ncamera 0 0 4 0 0 0 0 1 0 1\n'
                'material base diffuse 1 1 1\nquad base -10 -10 0 20 0 0 0 20 0\nenv 1 1 1\n')
        const=common+'albedo-map base constant.pfm\n'
        fixed,_=render(exe,folder,'constant-fixed',const,8)
        sampled,info=render(exe,folder,'constant-sampled',const,8,('--stochastic-albedo',))
        assert fixed==sampled,(fixed,sampled)
        assert info['stochastic_albedo'] is True
        scene=common+'albedo-map base color.pfm\n'
        filtered,info=render(exe,folder,'filtered',scene,65536)
        stochastic,_=render(exe,folder,'sampled',scene,65536,('--stochastic-albedo',))
        assert info['stochastic_albedo'] is False
        assert max(abs(a-b) for a,b in zip(filtered,stochastic))<.012,(filtered,stochastic)
        # Multiple wrapped coordinates and a footprint spanning nonzero mips.
        texels=[]
        for y in range(32):
            for x in range(32): texels.extend((.1,.25,.7) if (x+y)%2 else (.9,.65,.2))
        (folder/'highfreq.pfm').write_bytes(b'PF\n32 32\n-1.0\n'+struct.pack('<'+str(len(texels))+'f',*texels))
        multi=('size 8 8\ncamera 0 0 4 0 0 0 0 1 0 36\n'
               'material base diffuse 1 1 1\nquad base -2 -2 0 4 0 0 0 4 0\n'
               'env 1 1 1\nuv-transform base 1.7 1.3 -.6 .23\n'
               'albedo-map base highfreq.pfm\n')
        filtered,_=render(exe,folder,'mip-filtered',multi,16384)
        stochastic,_=render(exe,folder,'mip-sampled',multi,16384,('--stochastic-albedo',))
        assert max(abs(a-b) for a,b in zip(filtered,stochastic))<.03
        render(exe,folder,'sobol',scene,1,('--stochastic-albedo','--path-sobol','--camera-sobol'),False)
        render(exe,folder,'no-map',common,1,('--stochastic-albedo',),False)
        print('DXR stochastic texture matches constant case and converges to filtered result')


if __name__=='__main__': main()
