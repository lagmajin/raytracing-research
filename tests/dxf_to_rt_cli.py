from pathlib import Path
import math, struct, subprocess, sys, tempfile
tool=Path(__file__).resolve().parents[1]/'tools/dxf_to_rt.py'
def run(*args,ok=True):
    p=subprocess.run([sys.executable,tool,*map(str,args)],capture_output=True,text=True); assert (p.returncode==0)==ok,p.stderr
def main():
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp); source=d/'mesh.dxf'; scene=d/'mesh.rt'
        source.write_text('0\nSECTION\n2\nENTITIES\n0\n3DFACE\n10\n-1\n20\n-1\n30\n0\n11\n1\n21\n-1\n31\n0\n12\n1\n22\n1\n32\n0\n13\n-1\n23\n1\n33\n0\n0\nENDSEC\n0\nEOF\n')
        run(source,scene,'--size','16','16'); original=scene.read_bytes(); assert original.count(b'triangle dxf_mesh ')==2
        # Real-world DXF commonly has HEADER/TABLES before ENTITIES, including nonzero groups.
        original_dxf=source.read_text()
        source.write_text('0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1027\n0\nENDSEC\n'+original_dxf)
        run(source,d/'with-header.rt','--size','16','16')
        assert (d/'with-header.rt').read_bytes()==original
        source.write_text(original_dxf)
        run(source,scene,ok=False); assert scene.read_bytes()==original
        for exe in map(Path,sys.argv[1:]):
            out=d/(exe.stem+'.pfm'); flags=['--no-stats','--compact-mesh'] if 'dxr' in exe.stem else []
            p=subprocess.run([exe,scene,out,'2','17','2',*flags],capture_output=True,text=True); assert p.returncode==0,p.stderr
            magic,dims,scale,payload=out.read_bytes().split(b'\n',3); assert magic==b'PF' and dims==b'16 16' and float(scale)==-1
            values=struct.unpack('<768f',payload); assert all(map(math.isfinite,values)) and any(x>0 for x in values)
        source.write_text(source.read_text().replace('3DFACE','LINE')); run(source,scene,'--force',ok=False); assert scene.read_bytes()==original
if __name__=='__main__': main()
