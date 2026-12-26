"""Exercise the opt-in selector with a real renderer and existing-file guard."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

root=Path(__file__).resolve().parents[1]
exe=Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as folder:
    out=Path(folder)/'selection.json'
    command=[sys.executable,str(root/'tools/select_cpu_traversal.py'),str(root/'scenes/cornell.rt'),
             '--renderer',str(exe),'--spp','1','--depth','2','--repeats','2',
             '--seeds','71','73','--frames-per-build','2','--output',str(out)]
    subprocess.run(command,check=True,capture_output=True,text=True)
    report=json.loads(out.read_text(encoding='utf-8'))
    assert report['selected'] in ('default','single8')
    assert len(report['measurements'])==2 and all(row['images_equal'] for row in report['measurements'])
    assert report['flags']==([] if report['selected']=='default' else ['--single8','--interval8','--guard-faces'])
    assert len(report['renderer_sha256'])==64
    previous=out.read_bytes()
    assert subprocess.run(command,capture_output=True).returncode!=0
    assert out.read_bytes()==previous
    scene=Path(folder)/'environment.rt'
    scene.write_text((root/'scenes/cornell.rt').read_text(encoding='utf-8')+'\nenv .1 .2 .3\n',encoding='utf-8')
    probe=subprocess.run([sys.executable,str(root/'tools/select_cpu_traversal.py'),str(scene),
                          '--renderer',str(exe),'--spp','1','--depth','2','--repeats','2',
                          '--seeds','71','--env-nee','--env-uniform-share','.25','--camera','iid'],check=True,capture_output=True,text=True)
    env_report=json.loads(probe.stdout)
    assert env_report['timing_mode']=='separate_processes' and '--env-nee' in env_report['common_flags'] and '--env-uniform-share' in env_report['common_flags']
    assert all(row['images_equal'] for row in env_report['measurements'])
