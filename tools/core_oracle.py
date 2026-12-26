"""Mitsuba references shared by all geometry optimizations. Run from the repo root."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from core_scenes import write_scene
from reference import mitsuba_scene, read_scene


def relative(image, ref):
    return float(np.linalg.norm(image.astype(float) - ref) / np.linalg.norm(ref.astype(float)))


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reference_file(root, scene, width, depth, spp):
    return root / f"{scene}-{width}-d{depth}-s{spp}.npy"


def load_reference(root, scene, path, width, depth, spp):
    file = reference_file(root, scene, width, depth, spp)
    info = json.loads(file.with_suffix(".json").read_text())
    if info["scene_sha256"] != fingerprint(path) or info["array_sha256"] != fingerprint(file):
        raise ValueError(f"stale reference {file}")
    return np.load(file, allow_pickle=False), info


def make_reference(root, scene, width, depth, spp):
    import mitsuba as mi

    if spp <= 0 or spp % 2:
        raise ValueError("use an even positive reference spp")
    path = write_scene(root, scene, width)
    file = reference_file(root, scene, width, depth, spp)
    model = mitsuba_scene(read_scene(path), mi, depth, batch_triangles=True)
    seeds = [96421, 118237]
    a, b = [np.array(mi.render(model, seed=s, spp=spp // 2), dtype=float) for s in seeds]
    mean = .5 * (a + b)
    if not np.isfinite(mean).all() or np.linalg.norm(mean) == 0:
        raise ValueError(f"invalid reference {scene}")
    np.save(file, mean, allow_pickle=False)
    info = dict(scene=scene, width=width, depth=depth, spp=spp, seeds=seeds,
                backend=mi.variant(), mitsuba=mi.__version__, half_difference_l2=relative(a, mean),
                scene_sha256=fingerprint(path), array_sha256=fingerprint(file))
    file.with_suffix(".json").write_text(json.dumps(info, indent=2) + "\n")
    print(scene, "half difference %", round(100 * info["half_difference_l2"], 5), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=Path("out/core/oracle"))
    ap.add_argument("--width", type=int, default=96)
    ap.add_argument("--depth", type=int, default=5)
    ap.add_argument("--spp", type=int, default=2048)
    ap.add_argument("--scenes", nargs="+", default="room layers grid terrain scatter mixed mesh large".split())
    args = ap.parse_args()
    import mitsuba as mi
    mi.set_variant("scalar_rgb")
    for scene in args.scenes:
        make_reference(args.root, scene, args.width, args.depth, args.spp)
