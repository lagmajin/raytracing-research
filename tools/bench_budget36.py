"""Real variable-spp CPU/DXR rendering, equal primary sample counts."""
from bench_curve36 import plain, joint
from bench_light36 import run, root, scene, qmc
import numpy as np
import json
from time import perf_counter_ns


def allocate(score, tile, mean=8):
    h, w = score.shape
    scores = score.reshape(h//tile, tile, w//tile, tile).mean((1, 3)).ravel()
    order = np.argsort(-scores, kind="stable")
    budget = np.full(len(order), mean, dtype=np.uint8)
    for i in range(len(order)//3):
        hi = order[i]
        lo = order[::-1][2*i:2*i+2]
        if scores[hi] <= 2*scores[lo].sum():
            break
        budget[hi], budget[lo] = mean*2, mean//2
    assert budget.mean() == mean
    return budget.reshape(h//tile, w//tile).repeat(tile, 0).repeat(tile, 1)


def summarize(tag, folder=root, ref_spp=4096):
    prefix = "mi-" if ref_spp == 4096 else f"mi-{ref_spp}-"
    ref = np.mean([np.load(folder/f"{prefix}{s}.npy").astype(float) for s in (632,914)], axis=0)
    y = (len(ref)+2)//3
    rows = json.loads((folder/f"{tag}.json").read_text())
    output = []
    for dev, name in sorted(set((r["device"], r["method"]) for r in rows)):
        group = [r for r in rows if r["device"] == dev and r["method"] == name]
        imgs = np.stack([np.load(folder/f"{tag}-{dev}-{name}-{r['seed']}.npy") for r in group]).astype(float)
        lower = np.linalg.norm((imgs-ref)[:, y:].reshape(len(group), -1), axis=1)/np.linalg.norm(ref[y:])
        times = [np.median(r["ms"]) for r in group]
        result = dict(device=dev, method=name, ms=float(np.median(times)),
                      full=np.mean([r["l2"] for r in group]), lower=lower.mean(),
                      variance=imgs.var(axis=0, ddof=1).mean(),
                      lower_variance=imgs[:, y:].var(axis=0, ddof=1).mean(),
                      bounce=np.mean([r["bounce"] for r in group]), shadow=np.mean([r["shadow"] for r in group]))
        print(dev, name, *np.round(list(result.values())[2:], 6))
        output.append(result)
    (folder/f"{tag}-summary.json").write_text(json.dumps(output, indent=1)+"\n")


def plan(folder, tag, a, b, tile):
    path = folder/f"{tag}-{tile}.raw"
    timings = []
    for _ in range(31):
        start = perf_counter_ns()
        values = allocate(((a-b)**2).mean(axis=2), tile)
        timings.append((perf_counter_ns()-start)/1e6)
    values.tofile(path)
    info = dict(histogram=np.bincount(values.ravel()).tolist(), median_ms=np.median(timings[1:]))
    path.with_suffix(".json").write_text(json.dumps(info)+"\n")
    return f" --sample-budget {path.as_posix()}"


if __name__ == "__main__":
    # One shared map from two independent CPU pilot renders in bench_curve36.
    a,b = [np.load(root/f"curve-cpu-cv4-{s}.npy").astype(float) for s in (1201,1303)]
    opts = plan(root,"budget",a,b,16)
    run("verifybudget", {"cv":plain+opts, "rr":joint+opts}, [1451], spp=8)
    values = np.fromfile(opts.split()[-1], dtype=np.uint8).reshape(a.shape[:2])
    for d in ("cpu","gpu"):
        for m in ("cv","rr"):
            out = np.load(root/f"verifybudget-{d}-{m}-1451.npy")
            for n in np.unique(values):
                fixed = np.load(root/f"curve-{d}-{m}{n}-1451.npy")
                np.testing.assert_allclose(out[values==n],fixed[values==n],rtol=1e-5,atol=1e-6)
    methods = {"power":qmc, "cv":plain, "cv16tile":plain+opts,
               "rr":joint, "rr16tile":joint+opts}
    for tile in (1,4,8):
        methods[f"cv{tile}tile"] = plain+plan(root,"budget",a,b,tile)
    run("budget",methods,(3011,3119,3217,3323,3433,3539),spp=8)
    summarize("budget")
