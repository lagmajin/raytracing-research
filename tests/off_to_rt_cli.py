"""Exercise OFF and NOFF import and render on CPU and optionally DXR."""
from pathlib import Path
import subprocess
import sys
import tempfile

TOOL=Path(__file__).resolve().parents[1]/'tools/off_to_rt.py'
def main():
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp); src=p/'mesh.off'; out=p/'mesh.rt'
        src.write_text('COFF\n3 1 0\n-1 -1 0 255 0 0 255\n1 -1 0 0 255 0 255\n0 1 0 0 0 255 255\n3 0 1 2\n')
        q=subprocess.run([sys.executable,TOOL,src,out,'--size','16','16'],capture_output=True,text=True)
        assert q.returncode==0 and 'colors are not preserved' in q.stderr,q.stderr
        original=out.read_bytes()
        for exe in sys.argv[1:]:
            flags=['--no-stats','--compact-mesh'] if 'dxr' in Path(exe).stem else []
            q=subprocess.run([str(Path(exe).resolve()),out,p/'render.pfm','2','17','2',*flags],capture_output=True,text=True)
            assert q.returncode==0,q.stderr
        src.write_text('NOFF\n3 1 0\n-1 -1 0 0 0 1\n1 -1 0 0 0 1\n0 1 0 0 0 1\n3 0 1 2\n')
        obj=p/'mesh.obj'; q=subprocess.run([sys.executable,TOOL,src,obj,'--format','obj'],capture_output=True,text=True)
        assert q.returncode==0 and 'f 1//1 2//2 3//3' in obj.read_text(),q.stderr
        src.write_text('OFF\n3 1 0\n0 0 0\n1 0 0\n0 1 0\n3 0 1 3\n')
        q=subprocess.run([sys.executable,TOOL,src,out,'--force'],capture_output=True,text=True)
        assert q.returncode!=0 and out.read_bytes()==original
if __name__=='__main__': main()
