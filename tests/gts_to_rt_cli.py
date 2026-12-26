from pathlib import Path
import math, struct, subprocess, sys, tempfile
tool=Path(__file__).resolve().parents[1]/'tools/gts_to_rt.py'
def run(*args,ok=True):
    p=subprocess.run([sys.executable,tool,*map(str,args)],capture_output=True,text=True); assert (p.returncode==0)==ok,p.stderr
def main():
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp); source=d/'mesh.gts'; scene=d/'mesh.rt'
        source.write_text('4 5 2\n-1 -1 0\n1 -1 0\n1 1 0\n-1 1 0\n1 2\n2 3\n3 1\n3 4\n4 1\n1 2 3\n3 4 5\n')
        run(source,scene,'--size','16','16'); original=scene.read_bytes(); assert original.count(b'triangle gts_mesh ')==2
        run(source,scene,ok=False); assert scene.read_bytes()==original
        for exe in map(Path,sys.argv[1:]):
            out=d/(exe.stem+'.pfm'); flags=['--no-stats','--compact-mesh'] if 'dxr' in exe.stem else []
            p=subprocess.run([exe,scene,out,'2','17','2',*flags],capture_output=True,text=True); assert p.returncode==0,p.stderr
            magic,dims,scale,payload=out.read_bytes().split(b'\n',3); assert magic==b'PF' and dims==b'16 16' and float(scale)==-1
            values=struct.unpack('<768f',payload); assert all(map(math.isfinite,values)) and any(x>0 for x in values)
        source.write_text(source.read_text().replace('3 4 5\n','1 4 5\n')); run(source,scene,'--force',ok=False); assert scene.read_bytes()==original
if __name__=='__main__': main()
