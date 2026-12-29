"""Static instruction counts for precompiled Wavefront variants, never SASS."""
import json
from pathlib import Path
import subprocess
import tempfile


def run(*cmd):
    return subprocess.check_output(cmd, text=True)


def dxil(key):
    data = run("dxc", "-dumpbin", "build-hybrid-preview-dxr/pathtrace.dxil.wave.checker."+key)
    calls = [s for s in data.splitlines() if " call " in s]
    return {op: sum(("@dx.op."+op+("(" if op=="barrier" else ".")) in s for s in calls)
            for op in ("bufferLoad", "rawBufferLoad", "dot3", "barrier")}


def spirv(tmp, phase, hair=0, links=0, route=0, rows=8, bounce=0):
    shader = "build-hybrid-preview-vulkan/nri-shaders/nri_hybrid_direct_shadow.comp.spv.wave"
    args = f"84:{phase} 85:{hair} 86:{links} 87:{bounce} 88:{route} 113:{rows}"
    run("spirv-opt", "--set-spec-const-default-value", args, "--freeze-spec-const",
        "--fold-spec-const-op-composite", "-O", shader, "-o", tmp)
    run("spirv-val", "--target-env", "vulkan1.2", tmp)
    data = run("spirv-dis", tmp).split()
    return {op:data.count(op) for op in ("OpLoad", "OpDot", "OpControlBarrier")}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)/"study.spv"
        variants = {"0":(0,), "h0":(0,1), "2":(2,), "h2":(2,1), "1":(1,), "t0":(1,0,1)}
        variants.update({f"r{i}":(1,0,0,i) for i in (1,2,3,9,10,13,14,15,16)})
        variants.update({f"d{i}":(0,0,0,i) for i in (11,12,14,15)})
        variants.update({f"s{i}":(2,0,0,0,i) for i in (4,16)})
        variants.update({f"b{i}":(1,0,0,0,8,i) for i in (1,2,3)})
        print(json.dumps({k:dict(dxil=dxil(k),spirv=spirv(tmp,*v)) for k,v in variants.items()}))
