"""CPU/DXR environment mixture control and Light Mix parity checks."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def pixel(path):
    magic,size,scale,data=path.read_bytes().split(b'\n',3)
    assert magic==b'PF' and size==b'1 1' and float(scale)==-1
    return struct.unpack('<3f',data)


def run(command,ok=True):
    result=subprocess.run([str(x) for x in command],capture_output=True,text=True)
    if (result.returncode==0)!=ok:
        raise AssertionError(f'{command}: {result.stdout}\n{result.stderr}')


def main():
    cpu,mix,dxr=(Path(p).resolve() for p in sys.argv[1:4])
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        scene=root/'scene.rt'
        scene.write_text('''size 1 1
camera 0 0 4 0 0 0 0 1 0 .01
material matte diffuse .8 .8 .8
object receiver
quad matte -2 -2 0 4 0 0 0 4 0
env 1 1 1
''',encoding='utf-8')
        for name,exe,mixed,gpu in (('cpu',cpu,False,False),('cpu-mix',mix,True,False),
                                   ('dxr',dxr,False,True),('dxr-mix',dxr,True,True)):
            def render(label,extra,ok=True):
                out=root/(name+'-'+label+('' if mixed else '.pfm'))
                flags=['--light-mix'] if mixed and gpu else []
                run([exe,scene,out,'8192','1234','2','--env-nee',*extra,*flags],ok)
                if not ok:
                    assert not out.exists()
                    return None
                meta=json.loads(((out/'manifest.json') if mixed else Path(str(out)+'.json')).read_text(encoding='utf-8'))
                image=out/'environment.pfm' if mixed else out
                return pixel(image),meta,image.read_bytes()
            default=render('default',[])
            explicit=render('explicit',['--env-uniform-share','0.1'])
            assert default[2]==explicit[2],name
            assert abs(default[1]['environment_uniform_share']-.1)<1e-7
            precise=render('precise',['--env-uniform-share','0.123456789012345'])
            assert abs(precise[1]['environment_uniform_share']-0.123456789012345)<1e-15,name
            for label,value in (('mostly-importance','.001'),('quarter','.25'),('uniform','1')):
                result=render(label,['--env-uniform-share',value])
                assert all(abs(v-.8)<.04 for v in result[0]),(name,value,result[0])
                assert abs(result[1]['environment_uniform_share']-float(value))<1e-7
            for label,value in (('zero','0'),('negative','-1'),('over','1.1'),
                                ('nan','nan'),('junk','0.5x'),('tiny','1e-7')):
                render(label,['--env-uniform-share',value],False)
            render('duplicate',['--env-uniform-share','.1','--env-uniform-share','.2'],False)
            out=root/(name+'-without-nee')
            run([exe,scene,out,'1','1','2','--env-uniform-share','.1',*(['--light-mix'] if mixed and gpu else [])],False)
            assert not out.exists()
        print('environment mixture controls pass on CPU and DXR')


if __name__=='__main__': main()
