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
        emission=folder/(name+'-emission.raw')
        subprocess.run([str(renderer),str(root/'scenes/cornell.rt'),str(beauty),'4','123','4',
                        '--denoise-aov',str(guides),'--emission-aov',str(emission)],check=True,capture_output=True)
        command=[sys.executable,str(root/'tools/denoise_oidn.py'),str(beauty),str(result),
                 '--probe',str(probe),'--oidn-bin',str(runtime),'--guides',str(guides),'--threads','2']
        subprocess.run(command,check=True,capture_output=True)
        output=read_pfm(result)
        assert output.shape==read_pfm(beauty).shape and np.isfinite(output).all()
        before=result.read_bytes()
        assert subprocess.run(command,capture_output=True).returncode!=0 and result.read_bytes()==before
        # Each first-hit emission AOV is the same path and sample set.
        # PFM and raw encodings must produce identical preserved results.
        raw=read_pfm(beauty); h,w=raw.shape[:2]
        emit=np.fromfile(emission,dtype='<f4').reshape(h,w,3)
        assert np.max(emit)>1
        epfm=folder/(name+'-emission.pfm')
        epfm.write_bytes(f'PF\n{w} {h}\n-1.0\n'.encode()+np.ascontiguousarray(emit[::-1],dtype='<f4').tobytes())
        def preserve(path,kind,value):
            cmd=[sys.executable,str(root/'tools/denoise_oidn.py'),str(beauty),str(path),
                 '--probe',str(probe),'--oidn-bin',str(runtime),'--threads','2',kind,str(value)]
            return subprocess.run(cmd,capture_output=True)
        a=folder/(name+'-preserve-raw.pfm'); b=folder/(name+'-preserve-pfm.pfm')
        assert preserve(a,'--emission-raw',emission).returncode==0
        assert preserve(b,'--emission-pfm',epfm).returncode==0
        np.testing.assert_array_equal(read_pfm(a),read_pfm(b))
        residual=folder/(name+'-residual.pfm')
        residual.write_bytes(f'PF\n{w} {h}\n-1.0\n'.encode()+np.ascontiguousarray(np.maximum(raw-emit,0)[::-1],dtype='<f4').tobytes())
        filtered=folder/(name+'-filtered-residual.pfm')
        subprocess.run([sys.executable,str(root/'tools/denoise_oidn.py'),str(residual),str(filtered),
                        '--probe',str(probe),'--oidn-bin',str(runtime),'--threads','2'],check=True,capture_output=True)
        np.testing.assert_allclose(read_pfm(a),read_pfm(filtered)+emit,rtol=2e-6,atol=2e-6)
        bad=folder/(name+'-bad.raw'); np.full((h,w,3),100,dtype='<f4').tofile(bad)
        invalid=folder/(name+'-invalid.pfm')
        assert preserve(invalid,'--emission-raw',bad).returncode!=0 and not invalid.exists()
