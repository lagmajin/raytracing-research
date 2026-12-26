"""Optional OIDN end-to-end check using separately supplied official runtime."""
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tools'))
from pfm import read_pfm

cpu,dxr,probe,runtime=(Path(arg).resolve() for arg in sys.argv[1:5])
with tempfile.TemporaryDirectory() as folder:
    folder=Path(folder)
    for name,renderer in (('cpu',cpu),('dxr',dxr)):
        beauty=folder/(name+'.pfm'); guides=folder/(name+'-guide'); result=folder/(name+'-denoised.pfm')
        subprocess.run([str(renderer),str(root/'scenes/cornell.rt'),str(beauty),'4','123','4',
                        '--denoise-aov',str(guides)],check=True,capture_output=True)
        command=[sys.executable,str(root/'tools/denoise_oidn.py'),str(beauty),str(result),
                 '--probe',str(probe),'--oidn-bin',str(runtime),'--guides',str(guides),'--threads','2']
        subprocess.run(command,check=True,capture_output=True)
        output=read_pfm(result)
        assert output.shape==read_pfm(beauty).shape and np.isfinite(output).all()
        before=result.read_bytes()
        assert subprocess.run(command,capture_output=True).returncode!=0 and result.read_bytes()==before
