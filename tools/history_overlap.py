"""CPU block reuse, #18/#19. Independent Mitsuba references for cross MSE."""
import json
from pathlib import Path
import subprocess
import time
import numpy as np
import mitsuba as mi
from make_lights import make_scene
from reference import read_scene, mitsuba_scene, read_pfm

mi.set_variant("scalar_rgb")
root = Path("out/overlap")
root.mkdir(parents=True, exist_ok=True)
scene = root / "walls.rt"
scene.write_text(make_scene(3, "occluded"))
model = mitsuba_scene(read_scene(scene), mi, 6)
a,b = [np.array(mi.render(model, spp=2048, seed=s), dtype=float) for s in (632,914)]
ref = (a+b)/2
times, rows = [], []


def block(seed):
    out = root / "block.pfm"
    subprocess.run(["build/rt_render", scene, out, "4", str(seed), "6", "--camera-iid",
                    "--light-sampling", "tree"], check=True, stdout=subprocess.DEVNULL)
    times.append(json.loads(Path(str(out)+".json").read_text())["render_ms"])
    return read_pfm(out).astype(float)


def weight(n, m, shared):
    # Var(K), Var(H), Cov(K,H) in units of one block variance
    if n == m == shared:
        return 0.
    return (m-shared)/(m+n-2*shared)


for trial in range(16):
    blocks = [block(37001+10*trial+i) for i in range(5)]
    for n,m in ((1,4),(4,1)):
        k = np.mean(blocks[:n],axis=0)
        for overlap in (0,1):
            h = np.mean(blocks[n-overlap:n-overlap+m],axis=0)
            for gain in (1.,1.1):
                y = h*gain
                d = y-k
                den = np.mean(d*d)
                num = np.mean((ref-k)*d)
                for mode,w in (("fresh",0.),("half",.5),("count",m/(m+n)),
                               ("aware",weight(n,m,overlap))):
                    t = time.perf_counter_ns()
                    x = (1-w)*k+w*y
                    ns = time.perf_counter_ns()-t
                    rows.append(dict(trial=trial,n=n,m=m,overlap=overlap,gain=gain,mode=mode,
                        beta=w,rel=float(np.linalg.norm(x-ref)/np.linalg.norm(ref)),
                        bias=float(x.mean()/ref.mean()-1),cross=float(np.mean((x-a)*(x-b))),
                        num=float(num),den=float(den),blend_ns=ns))
                    assert np.isfinite(x).all()
assert weight(1,1,1)==0 and weight(4,1,1)==0 and weight(1,4,1)==1
(root/"results.json").write_text(json.dumps(dict(render_ms=times,rows=rows),indent=1)+"\n")
print("block ms, blend us",np.median(times),np.median([r["blend_ns"] for r in rows])/1000)
for n in (1,4):
    for shared in (0,1):
        for gain in (1.,1.1):
            group=[r for r in rows if (r["n"],r["overlap"],r["gain"])==(n,shared,gain)]
            print(n,shared,gain,"oracle",round(float(np.clip(sum(r["num"] for r in group)/
                sum(r["den"] for r in group),0,1)),3))
            for mode in ("fresh","half","count","aware"):
                vals=[r for r in group if r["mode"]==mode]
                print(mode, np.round([100*np.mean([r["rel"] for r in vals]),
                    100*np.mean([r["bias"] for r in vals]),np.mean([r["cross"] for r in vals])],6))
