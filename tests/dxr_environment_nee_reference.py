"""Compare DXR environment NEE to independent high-spp CPU HDR estimates."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def run(command):
    result=subprocess.run([str(x) for x in command],capture_output=True,text=True)
    if result.returncode:
        raise AssertionError(f'{command}: {result.stdout}\n{result.stderr}')


def pixel(path):
    magic,size,scale,data=path.read_bytes().split(b'\n',3)
    assert magic==b'PF' and size==b'1 1' and float(scale)==-1
    return struct.unpack('<3f',data)


def main():
    gpu=Path(sys.argv[1]).resolve()
    cpu=Path(sys.argv[2]).resolve()
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        # Small asymmetric bright area on a weak 32x16 environment.
        data=[.01]*(32*16*3)
        for y in (7,8):
            for x in (23,24):
                for c in range(3): data[(y*32+x)*3+c]=100.
        (root/'sky.pfm').write_bytes(b'PF\n32 16\n-1.0\n'+struct.pack('<%df'%len(data),*data))
        base='''size 1 1
camera 0 0 4 0 0 0 0 1 0 .01
material matte diffuse .8 .8 .8
quad matte -2 -2 0 4 0 0 0 4 0
envmap sky.pfm
'''
        estimates={}
        for name,extra in (('clear',''),('blocked','sphere matte -.3 -.3 2 .38\n')):
            scene=root/(name+'.rt'); scene.write_text(base+extra,encoding='utf-8')
            ref=root/(name+'-reference.pfm')
            run([cpu,scene,ref,'262144','9001','2','--env-nee','--camera-iid','--workers','1'])
            reference=pixel(ref)
            assert min(reference)>0.1,reference
            values=[]
            for seed in (101,211,307):
                path=root/f'{name}-{seed}.pfm'
                run([gpu,scene,path,'16384',str(seed),'2','--env-nee','--no-stats'])
                actual=pixel(path)
                assert all(abs(a-b)<=.1*abs(b)+.03 for a,b in zip(actual,reference)),(name,seed,actual,reference)
                values.append(actual)
            mix=root/(name+'-mix')
            run([gpu,scene,mix,'16384','101','2','--env-nee','--light-mix'])
            layer=pixel(mix/'environment.pfm')
            assert all(abs(a-b)<=.1*abs(b)+.03 for a,b in zip(layer,reference)),(name,'mix',layer,reference)
            assert all(abs(a-b)<1e-6 for a,b in zip(pixel(mix/'beauty.pfm'),layer)),(name,'beauty',layer)
            estimates[name]=(reference,values)
        assert estimates['blocked'][0][0]<.8*estimates['clear'][0][0],estimates
        print('DXR HDR environment NEE versus independent CPU reference:',estimates)


if __name__=='__main__': main()
