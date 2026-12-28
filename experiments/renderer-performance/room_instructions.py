"""Static DXIL and optional exported NVIDIA disassembly diagnostics."""
import argparse
import json
from pathlib import Path
import re
import subprocess


def dxil(path, compiler):
    blob = subprocess.check_output([compiler, '-dumpbin', path]).decode(errors='replace')
    arrays = re.findall(r' = alloca \[(\d+) x (?:i32|float)\]', blob)
    return dict(bytes=path.stat().st_size, static_allocas=blob.count(' = alloca '),
                array_elements_32bit=sum(map(int,arrays)),
                ssa_definitions=len(re.findall(r'^\s*%\d+ = ',blob,re.M)))


def sass(text):
    # Only count instruction lines. Local memory is also used for addressable arrays.
    ops = re.findall(r'^\s*(?:/\*[0-9a-fA-F]+\*/|[0-9a-fA-F]+:)\s*'
                     r'(?:@!?U?P(?:T|\d+)\s+)?([A-Z][A-Z0-9]*)(?:\.|\s|;)',text,re.M)
    if not ops:
        raise ValueError('expected an exported shader listing with instruction addresses')
    return dict(static_instructions=len(ops),local_loads=ops.count('LDL'),local_stores=ops.count('STL'))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dxc',default='dxc')
    parser.add_argument('--sass',type=Path,nargs='*',default=[])
    args=parser.parse_args()
    result={v:dxil(Path('build-hybrid-preview-dxr')/('pathtrace.dxil.'+v),args.dxc)
            for v in ('roomhq','roomprofile','roomstill')}
    result['sass']={p.name:sass(p.read_text()) for p in args.sass}
    print(json.dumps(result,indent=2))
