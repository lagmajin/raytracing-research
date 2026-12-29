"""Issue 84: DXR DI spatial pair ablation. Times in milliseconds."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import time

import numpy as np
from bench_restir_gpu import read_pfm


def bench(exe, scene, folder, seeds):
    source = Path("scenes") / (scene + ".rt")
    target = folder / "scene.rt"
    target.write_text(source.read_text().replace("size 64 64", "size 128 128"))
    image = folder / "out.pfm"

    def run(seed, mode, spp=1):
        cmd = [exe, target, image, str(spp), str(seed), "4", "--no-stats", "--static-no-stats"]
        if mode:
            cmd += ["--resident", "11"]
            cmd += ["--ris-candidates" if mode == "local" else "--spatial-ris", "8"]
            if mode in ("pair", "match"):
                cmd += ["--ris-neighbors", mode]
        start = time.perf_counter()
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        elapsed = 1000*(time.perf_counter()-start)
        x = read_pfm(image)
        assert x.shape == (128,128,3) and np.isfinite(x).all()
        stats = json.loads(Path(str(image)+".json").read_text())
        return x, stats, elapsed

    ref = (run(900001, None, 512)[0]+run(900002, None, 512)[0])/2
    modes = ["local", "spatial", "pair", "match"]
    rows = []
    for i in range(seeds):
        for mode in modes[i%4:]+modes[:i%4]:
            x, stats, elapsed = run(101+i, mode)
            t = np.array(stats["resident_ms"])
            assert t.shape == (11,2)
            merge = stats.get("spatial_merge_ms", [])
            err = x-ref
            rows.append(dict(mode=mode, seed=101+i, gpu=float(np.median(t[:,0])),
                             wall=float(np.median(t[:,1])), process=elapsed,
                             merge=float(np.median(merge)) if merge else 0,
                             storage=stats["spatial_record_bytes"],
                             mse=float(np.mean(err**2)), signed=float(np.mean(err)),
                             smape=float(np.mean(2*np.abs(err)/(np.abs(x)+np.abs(ref)+.01)))))
    summary = {}
    for mode in modes:
        group = [r for r in rows if r["mode"]==mode]
        summary[mode] = {k:float((np.mean if k in ("mse","smape","signed") else np.median)(
            [r[k] for r in group])) for k in group[0] if k not in ("mode","seed")}
    print(scene, summary, flush=True)
    return dict(adapter=stats["adapter"], summary=summary, rows=rows)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe",default="build-hybrid-preview-dxr/Release/rt_dxr.exe")
    parser.add_argument("--seeds", type=int, default=8)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        results = {s:bench(args.exe,s,Path(tmp),args.seeds) for s in ("cornell","many_lights")}
    Path("docs/measurements/restir-pairs.json").write_text(json.dumps(results,indent=2)+"\n",newline="\n")
