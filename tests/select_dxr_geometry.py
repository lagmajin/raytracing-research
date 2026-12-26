"""Exercise the opt-in DXR selector and its output protection."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

root=Path(__file__).resolve().parents[1]
exe=Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as folder:
    output=Path(folder)/'selection.json'
    command=[sys.executable,str(root/'tools/select_dxr_geometry.py'),str(root/'scenes/cornell.rt'),
             '--renderer',str(exe),'--spp','1','--depth','2','--repeats','2','--seeds','71','73','--output',str(output)]
    subprocess.run(command,check=True,capture_output=True,text=True)
    report=json.loads(output.read_text(encoding='utf-8'))
    assert report['selected'] in ('default','compact_mesh')
    assert len(report['measurements'])==2 and all(row['images_equal'] for row in report['measurements'])
    assert report['flags']==([] if report['selected']=='default' else ['--compact-mesh'])
    previous=output.read_bytes()
    assert subprocess.run(command,capture_output=True).returncode!=0
    assert output.read_bytes()==previous
    scene=Path(folder)/'environment.rt'
    scene.write_text((root/'scenes/cornell.rt').read_text(encoding='utf-8')+'\nenv .1 .2 .3\n',encoding='utf-8')
    probe=subprocess.run([sys.executable,str(root/'tools/select_dxr_geometry.py'),str(scene),
                          '--renderer',str(exe),'--spp','1','--depth','2','--repeats','2',
                          '--seeds','71','--env-nee','--env-uniform-share','.25','--camera','iid'],check=True,capture_output=True,text=True)
    env_report=json.loads(probe.stdout)
    assert '--env-nee' in env_report['common_flags'] and '--env-uniform-share' in env_report['common_flags'] and all(row['images_equal'] for row in env_report['measurements'])
