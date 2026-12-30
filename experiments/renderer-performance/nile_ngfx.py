"""Capture CLAS dispatches separately from the resident benchmark."""
import os
import json
from pathlib import Path
import sys
from room_ngfx import capture,dest
from dxr_resident import exe

def metrics(folder):
    fields={}
    for line in (folder/'BASE/GPUTRACE_FRAME.xls').read_text(encoding='utf-8-sig').splitlines():
        key,_,value=line.partition('\t')
        if ('issue_stalled_' in key and key.endswith('per_cycle_elapsed') or
            'registers_allocated_shader_cs_queue_sync' in key or
            'shader_cs_reason_register_allocation.avg' in key or
            'warps_active_shader_cs_realtime' in key or key.startswith('rtcore__')):
            fields[key]=float(value)
    if not fields:
        raise RuntimeError(folder)
    return fields


if __name__=='__main__':
    if sys.argv[1]=='export':
        result={}
        for filename in sys.argv[2:]:
            for line in Path(filename).read_text().splitlines():
                if Path(line).is_absolute() and Path(line).name.startswith('clas-'):
                    directory=Path(line)
                    name=directory.name.split('-')[1]
                    result.setdefault(name,[]).append(metrics(directory))
        Path('docs/measurements/nile-ngfx.json').write_text(json.dumps(result,indent=2)+'\n')
        sys.exit(0)
    dest.mkdir(parents=True,exist_ok=True)
    os.environ['RT_CLAS_TRACE_SUBMITS']='1'
    ng=max((Path(os.environ['ProgramFiles'])/'NVIDIA Corporation').glob('Nsight Graphics */host/*/ngfx.exe'))
    for name in sys.argv[2:]:
        cmd=[exe,Path('out/interiors/kitchen/kitchen.rt'),dest/'nile.pfm','2','42','4',
             '--wave-stats','--clas-triangles','--clas-frames','32']
        if name!='base':
            cmd.append('--clas-'+name)
        capture(cmd,ng,'clas-'+name,metric_set=int(sys.argv[1]))
