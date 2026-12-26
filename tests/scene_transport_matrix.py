"""End-to-end smoke and matrix invariants for the scene-derived transport probe."""
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import numpy as np
except ImportError:
    raise SystemExit(77)

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
from scene_transport_analyze import analyze,read


def main():
    exe=Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as temp:
        out=Path(temp)/"matrix.bin"
        subprocess.run([exe,ROOT/"scenes/cornell.rt",out,"2"],check=True)
        e,k,cells=read(out)
        assert cells==2
        assert k.shape==(24,24) and np.count_nonzero(e)==4
        assert 0 < np.max(k.sum(axis=1)) < 1
        result=analyze(e,k,4)
        assert result["spectral_radius"]<1
        assert result["methods"]["coarse"]["errors"][3] < result["methods"]["fixed"]["errors"][3]
        analyzer=ROOT/"tools/scene_transport_analyze.py"
        wrong=subprocess.run([sys.executable,analyzer,out,"--cells","4"],
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        assert wrong.returncode != 0
        subprocess.run([sys.executable,analyzer,out,"--cells","2","--output",Path(temp)/"result.json"],
                       check=True,stdout=subprocess.DEVNULL)
        random1=Path(temp)/"random1.bin"
        random2=Path(temp)/"random2.bin"
        for path,seed in ((random1,19),(random2,19)):
            subprocess.run([exe,ROOT/"scenes/cornell.rt",path,"2","4",str(seed)],
                           check=True,stdout=subprocess.DEVNULL)
        assert random1.read_bytes()==random2.read_bytes()
        subprocess.run([exe,ROOT/"scenes/cornell.rt",random2,"2","4","23"],
                       check=True,stdout=subprocess.DEVNULL)
        assert random1.read_bytes()!=random2.read_bytes()
        glass=Path(temp)/"glass.rt"
        glass.write_text((ROOT/"scenes/cornell.rt").read_text()+
                         "\nmaterial glass glass 1 1 1 1.5\nsphere glass 0 1 0 .1\n")
        unsupported=Path(temp)/"unsupported.bin"
        result=subprocess.run([exe,glass,unsupported,"2"],capture_output=True)
        assert result.returncode!=0 and not unsupported.exists()
        out.write_bytes(out.read_bytes()[:-1])
        try:
            read(out)
            raise AssertionError("truncated input accepted")
        except ValueError:
            pass


if __name__=="__main__":
    main()
