"""Generate 128-sample references at the turnaround of the live camera path."""
import tempfile
import subprocess
from pathlib import Path

from transport_reference import command, root, out, reference_settings


def shifted_reference(api,room):
    f=out/f'shifted-{api}-{room}.pfm'
    cmd=command(api,Path('build-hybrid-preview-'+api),root/room,f,'--local-scene')
    source=Path(cmd[1])
    lines=source.read_text().splitlines()
    for j,line in enumerate(lines):
        if line.startswith('camera '):
            args=line.split()
            for i in (1,4):
                args[i]=str(float(args[i])+.024)
            lines[j]=' '.join(args)
            break
    else:
        raise ValueError('missing camera')
    reference_settings(api,cmd)
    with tempfile.NamedTemporaryFile(mode='w',dir=source.parent,suffix='.rt',delete=False) as tmp:
        tmp.write('\n'.join(lines)+'\n')
    cmd[1]=tmp.name
    try:
        p=subprocess.run(cmd,capture_output=True,text=True)
    finally:
        Path(tmp.name).unlink()
    if p.returncode:
        raise RuntimeError(p.stderr[-600:])
    print(api,room,flush=True)


if __name__=='__main__':
    for api in ('dxr','vulkan'):
        for room in ('kitchen','bathroom'):
            shifted_reference(api,room)
