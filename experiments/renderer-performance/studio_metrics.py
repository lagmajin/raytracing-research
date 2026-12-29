"""Compare same-view studio A/B files or decode RT_STUDIO_RAYS and RT_STUDIO_HITS outputs."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from auto_lod import read_pfm


def load(path):
    if path.suffix.lower() == ".pfm":
        image = read_pfm(path)
    else:
        with Image.open(path) as src:
            image = np.asarray(src.convert("RGB"))
    if not np.isfinite(image).all():
        raise ValueError(f"nonfinite image {path}")
    return image.astype(np.float64)


def timing_report(paths, *, frames=False):
    """One homogeneous condition per call. Never combine counter runs with beauty."""
    rows, stages, memory = [], [], []
    batches, variants, waits = [], set(), []
    for path in paths:
        lines = path.read_text(encoding="utf8").splitlines()
        if not lines or not lines[-1].startswith('{"api"'):
            raise ValueError(f"incomplete studio_ab log: {path}")
        rows.append(json.loads(lines[-1]))
        # One automatic policy can choose a different width for every job.
        automatic=any(l.startswith("studio_pressure_percent=") for l in lines)
        policy="auto" if automatic else any(l.startswith("studio_flow_ms=") for l in lines)
        variants.add((policy,tuple(line for line in lines if line.startswith(
            ("studio_variants=","studio_local=","studio_resolve=")))))
        batch = [line for line in lines if line.startswith("studio_frames_ms=")]
        if len(batch) != int(frames):
            raise ValueError(f"check frame timing mode for {path}")
        if frames:
            batches.append(list(map(float,batch[0].split("=")[1].split(","))))
        # Fence intervals can include AS uploads, competing work and readback.
        # Sum only within the submission log, never add them to GPU timestamps.
        wait = [float(line.split()[0].split("=")[1]) for line in lines if line.startswith("studio_wait_ms=")]
        if wait:
            if not np.isfinite(wait).all() or min(wait)<0:
                raise ValueError("invalid fence duration")
            waits.append(sum(wait))
        for line in lines:
            if line.startswith("studio_stages_ms="):
                stages.append(list(map(float,line.split("=")[1].split(","))))
            if line.startswith("studio_budget=complete "):
                memory.append(int(dict(item.split("=") for item in line.split())["local"]))
    if len({(r["api"],r["spp"],r["selector"],r.get("bounce")) for r in rows})!=1 or len(stages) not in (0,len(rows)):
        raise ValueError("mixed API, sample count, selector or stage instrumentation")
    if len(variants)!=1 or (frames and (len({len(b) for b in batches})!=1 or stages)):
        raise ValueError("mixed shader variants or frame batches")
    ms = np.concatenate(batches) if frames else np.asarray([r["gpu_ms"] for r in rows])
    if not np.isfinite(ms).all() or (ms<=0).any():
        raise ValueError("invalid GPU time")
    # Nearest rank: for short runs the tails are simply the maximum.
    p95,p99 = np.percentile(ms,[95,99],method="inverted_cdf")
    return dict(api=rows[0]["api"],spp=rows[0]["spp"],n=len(ms),draws=len(rows),
                unique_images=len({r["sha256"] for r in rows}),median_ms=float(np.median(ms)),
                p95_ms=float(p95),p99_ms=float(p99),over_500=int((ms>500).sum()),
                median_fence_total_ms=float(np.median(waits)) if len(waits)==len(rows) else None,
                median_gpu_total_ms=float(np.median([r["gpu_ms"] for r in rows])),
                median_stages_ms=np.median(stages,axis=0).tolist() if stages else None,
                max_completion_local_bytes=max(memory,default=None))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--logs", action="store_true", help="same-setting studio_ab logs, one draw per file")
    modes.add_argument("--frames", action="store_true", help="resident studio_ab logs, include every GPU frame")
    modes.add_argument("--reference", type=Path)
    modes.add_argument("--rays", action="store_true")
    modes.add_argument("--gloss", action="store_true", help="decode RT_STUDIO_GLOSS_COUNTS PFM")
    modes.add_argument("--hits", action="store_true", help="decode RT_STUDIO_HITS diagnostic PFM")
    parser.add_argument("images", nargs="+", type=Path)
    args = parser.parse_args()
    if args.logs or args.frames:
        print(json.dumps(timing_report(args.images,frames=args.frames)))
        return
    if args.reference:
        ref = load(args.reference)
    for path in args.images:
        image = load(path)
        row = {"file": str(path)}
        if args.rays or args.hits or args.gloss:
            if path.suffix.lower() != ".pfm" or (image < 0).any() or (image != np.floor(image)).any():
                raise ValueError("expected ray counts in linear PFM")
            if args.gloss:
                if not np.array_equal(image[...,0], image[...,1]+image[...,2]):
                    raise ValueError("invalid glossy proposal counts")
                attempted,invalid,valid=map(int,image.sum(axis=(0,1),dtype=np.uint64))
                row.update(attempted=attempted,invalid=invalid,valid=valid,
                           rejection=invalid/attempted if attempted else None)
                print(json.dumps(row))
                continue
            if args.hits:
                counts = image.astype(np.uint64)
                hits, trials = np.divmod(counts, 4096)
                if (hits > trials).any() or image.max() >= 2**24:
                    raise ValueError("invalid packed reuse counters")
                for k, name in enumerate(("light_map", "tail_prediction", "reconnection")):
                    n = int(trials[..., k].sum())
                    h = int(hits[..., k].sum())
                    row[name] = dict(trials=n, hits=h, rate=h/n if n else None)
                print(json.dumps(row))
                continue
            row.update(zip(("primary", "continuation_and_sss", "shadow"),
                           image.sum(axis=(0, 1), dtype=np.uint64).tolist()))
        else:
            if ref.shape != image.shape or path.suffix.lower() != args.reference.suffix.lower():
                raise ValueError("resolution or format mismatch")
            delta = image - ref
            row.update(mae=float(np.abs(delta).mean()), rmse=float(np.sqrt((delta**2).mean())),
                       p99=float(np.percentile(np.abs(delta), 99)))
        print(json.dumps(row))


if __name__ == "__main__":
    main()
