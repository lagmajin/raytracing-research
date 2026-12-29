"""A/B reprojection-plane rejection. Start in repo root with moving-gi references."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from live_indirect import command, root, out, update, read_pfm


def render(api, room, mode, f):
    vk = api == "vulkan"
    build = Path("build-hybrid-preview-" + api)
    audit = mode.endswith("audit")
    flag = "--" + (mode[:-5] + "-gi-audit" if audit else mode[:-2] + "-gi-view")
    cmd = command(api, build, root/room, f, "--temporal-view" if vk else flag)
    if vk:
        cmd[7] = build/"cuts"/(mode+".spv")
        cmd[cmd.index("--area-samples")+1] = "2"
        cmd += ["--mis", "--shadow-segment", "offset-origin"]
    times, images = [], []
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as p:
        try:
            update(p)
            for _ in range(32):
                update(p, "trace 0 0 0")
            for step in list(range(1, 13)) + list(range(11, -1, -1)):
                capture = step in (12, 0)
                op = "view" if capture else "trace"
                ms = update(p, f"{op} {step*.002} 0 0")
                if capture:
                    images.append(read_pfm(f, dtype=np.float32))
                else:
                    times.append(ms[0])
            if not audit:
                for step in (list(range(1, 13)) + list(range(11, -1, -1)))*3:
                    times.append(update(p, f"trace {step*.002} 0 0")[0])
        finally:
            if p.poll() is None:
                print("quit", file=p.stdin, flush=True)
    if p.returncode or min(times)<=0:
        raise RuntimeError((mode, p.returncode))
    return images, times


def compare(api, room, f):
    rows = {"api":api, "room":room}
    masks = {}
    for mode in ("motionaudit", "cacheaudit"):
        images, _ = render(api, room, mode, f)
        masks[mode] = []
        rows[mode] = []
        for im in images:
            if not np.all((im==0)|(im==1)) or np.any(im[:,:,2]>im[:,:,1]) or not im[:,:,0].any():
                raise ValueError("invalid audit output")
            rows[mode].append(im.sum((0,1),dtype=np.float64).tolist())
            masks[mode].append(im[:,:,1]>0)
    rejected = [a & ~b for a,b in zip(masks["motionaudit"],masks["cacheaudit"])]
    rows["new_rejects"] = [int(r.sum()) for r in rejected]
    rows["runs"] = []
    for mode in ("motiongi","cachegi","cachegi","motiongi"):
        images, times = render(api, room, mode, f)
        row = dict(mode=mode, median=float(np.median(times)), p95=float(np.percentile(times,95)),
                   fps=1000/float(np.mean(times)))
        for name, im, mask in zip(("shifted","reference"),images,rejected):
            err = ((im-read_pfm(out/f"{name}-{api}-{room}.pfm"))**2).mean(2)
            row[name] = dict(mse=float(err.mean()), rejected_mse=float(err[mask].mean()) if mask.any() else None)
        rows["runs"].append(row)
    print(json.dumps(rows, allow_nan=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", nargs="+", default=["dxr","vulkan"], choices=["dxr","vulkan"])
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        for api in args.api:
            for room in ("bathroom", "kitchen"):
                compare(api, room, Path(tmp)/"result.pfm")
