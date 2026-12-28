"""Load-sensitive offline tuning on the fixed six-pose validation path."""
import json
from pathlib import Path
import numpy as np
from room_beams import path
from room_shutter import native


def sample(room, leaf, bins, rotation=0, capture=None, measure=True):
    offsets = path[rotation:] + path[:rotation]
    r, _ = native(room, "vulkan", "roomhq", len(path), offsets=offsets, still=True,
                  stereo=False, ray_only=True, variant="roomprofile", openings=True,
                  panels=True, fast_openings=True, spatial=leaf, bins=bins,
                  capture=capture, paired=measure, batches=35 if measure else 1)
    return r


def probe(room, refs):
    hashes = {v["offset"]: v["reference"] for v in refs}
    rows = []
    for leaf, bins in [(0, True), (65536, True), (16777215, False), (16384, False)]:
        r = sample(room, leaf, bins)
        a, b = np.array(r["reference_ms"][2:]), np.array(r["batch_ms"][2:-1])
        assert len(a) == len(b) == 32 and np.all(a > 0) and np.all(b > 0)
        row = dict(leaf=leaf, bins=bins, blas=r["blas"], sort_ms=r["sort_ms"],
                   as_ms=r["as_ms"], reference=a.tolist(), candidate=b.tolist(),
                   order=r["order"][2:], hashes=[r["sha256"]])
        rows.append(row)
        print(room, leaf, bins, r["blas"], np.median(a), np.median(b),
              r["sha256"] == hashes[path[-1]], flush=True)
    return rows


def choose(rows):
    # Direction pilots are interleaved on the same AS. Compare rebuilds
    # only against a recent flat baseline, including setup over 600 frames.
    base = rows[0]
    costs = np.array(base["reference"])
    block = costs.reshape(-1, 4).mean(axis=1)
    if block.max() > 1.10 * block.min():
        return 0, False
    best = costs.mean() + base["as_ms"]/600
    choice = (0, False)
    for row in rows:
        if not row["valid"]:
            continue
        times = np.array(row["candidate"])
        if times.reshape(-1, 4).mean(axis=1).max() > 1.10 * times.mean():
            continue
        score = times.mean() + (row["as_ms"] + row["sort_ms"])/600
        if score < .98 * best and np.percentile(times, 95) <= np.percentile(costs, 95):
            choice, best = (row["leaf"], row["bins"]), score
    return choice


def tune(room, rows, refs):
    from room_shutter import dest
    hashes = {v["offset"]: v["reference"] for v in refs}
    before, after = dest/"flat.npy", dest/"trial.npy"
    base = sample(room, 0, False, capture=before, measure=False)
    if base["sha256"] != hashes[path[-1]]:
        raise RuntimeError("baseline changed")
    for row in rows:
        row["valid"] = row["hashes"][0] == hashes[path[-1]]
        if not row["valid"]:
            r = sample(room, row["leaf"], row["bins"], capture=after, measure=False)
            x,y = (np.load(f).reshape(1080,2,1920,2,3).mean(axis=(1,3)) for f in (before,after))
            row.update(changed=int(np.any(x!=y,axis=2).sum()), rmse=float(np.mean((x-y)**2)**.5))
            print(room, row["leaf"], row["changed"], row["rmse"], flush=True)
    # Only pay the remaining validation cost for a possible winner.
    while True:
        leaf,bins = choose(rows)
        if not leaf and not bins:
            break
        winner = next(r for r in rows if (r["leaf"],r["bins"]) == (leaf,bins))
        for i in range(1,len(path)):
            r = sample(room, leaf, bins, rotation=i, measure=False)
            winner["hashes"].append(r["sha256"])
            if r["sha256"] != hashes[path[i-1]]:
                winner["valid"] = False
                break
        if winner["valid"]:
            break
    output = sample(room, leaf, bins, measure=False)
    if output["sha256"] != hashes[path[-1]]:
        raise RuntimeError("selected shader changed")
    return dict(leaf=leaf,bins=bins,sha256=output["sha256"],rows=rows)


if __name__ == "__main__":
    root = Path("docs/measurements")
    refs = json.loads((root / "room-connections-vulkan-check.json").read_text())
    import sys
    if "--pilot" in sys.argv:
        data = json.loads(Path(sys.argv[sys.argv.index("--pilot")+1]).read_text())
    else:
        data = {room: probe(room, refs[room]) for room in ("kitchen", "bathroom")}
    data = {room: tune(room, rows, refs[room]) for room,rows in data.items()}
    (root / "room-spatial.json").write_text(json.dumps(data, indent=2)+"\n", newline="\n")
