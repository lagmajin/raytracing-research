"""Trace every certified shadow segment in the time-budget validation."""
from bench_light36 import root, cpu_flags
from reference import read_pfm
import json
import subprocess
import numpy as np


def audit(sub, tag, device):
    folder = root/sub
    rows = json.loads((folder/f"{tag}{device}.json").read_text())
    checks = []
    target = folder/"audit-time.pfm"
    for r in rows:
        if r["method"]!="trial" or "--clear-segments" not in r["flags"]:
            continue
        cpu = device=="cpu"
        args = ["build/rt_render" if cpu else "build/rt_dxr",folder/f"{sub}.rt",
                target,str(r["spp"]),str(r["seed"]),"6"]
        if cpu:
            args.extend(cpu_flags)
        args.extend(r["flags"].replace("--clear-segments","--audit-clear").split())
        subprocess.run(args,check=True,stdout=subprocess.DEVNULL)
        meta = json.loads(target.with_suffix(".pfm.json").read_text())
        old = np.load(folder/f"{tag}{device}-{device}-trial-{r['seed']}.npy")
        np.testing.assert_array_equal(old,read_pfm(target))
        count = meta["shadow_rays"]-r["shadow"]
        assert count>0 and (not cpu or meta["certified"]==count)
        checks.append(dict(scene=sub,device=device,seed=r["seed"],checked=count,
                           traced=meta["shadow_rays"],retained=r["shadow"]))
    print(sub,device,len(checks),sum(r["checked"] for r in checks),flush=True)
    return checks


if __name__=="__main__":
    results = audit("shift","confirm","cpu")
    for d in ("cpu","gpu"):
        results.extend(audit("baffle","verify256",d))
    assert len(results)==28
    (root/"audit-time.json").write_text(json.dumps(results,indent=1)+"\n")
