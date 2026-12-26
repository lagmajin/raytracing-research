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
