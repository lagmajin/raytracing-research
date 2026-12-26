"""Average repeated DXR spectral pairs in linear XYZ and record a split-sample noise estimate."""
import argparse
import json
from pathlib import Path
import tempfile

import numpy as np

from reference import write_pfm
from spectral_pair_bench import run
from spectral_report import preview
from spectral_scene import generate


def render(args):
    if args.size < 400 or args.frames < 2 or args.frames % 2 or args.spp < 1:
        raise ValueError("need size >= 400, positive spp and an even number of frames >= 2")
    generate(args.out, args.size, family=args.family, objects=True)
    halves = np.zeros((2, 2, args.size, args.size, 3))
    records = []
    # Limit the size of each GPU dispatch. The renderer reseeds every frame.
    for i in range(args.frames):
        with tempfile.TemporaryDirectory(dir=args.out) as tmp:
            seed = args.seed + i
            timing, images = run(args, Path(tmp), "pair", seed)
            if not np.isfinite(images).all() or np.min(images) < 0:
                raise ValueError("nonfinite or negative radiance in preview")
            halves[i % 2] += images
            records.append({"seed": seed, **timing})
    a, b = halves / (args.frames//2)
    result = (a+b)*.5
    noise = (a-b)*.5
    values = {}
    for name, signal, error in [("A", result[0], noise[0]), ("B", result[1], noise[1]),
                                ("A-B", result[0]-result[1], noise[0]-noise[1])]:
        values[name] = float(np.linalg.norm(error) / np.linalg.norm(signal))
    write_pfm(args.out/"room.pfm", result[0])
    write_pfm(args.out/"room.pfm.second.pfm", result[1])
    total = args.spp*args.frames
    metadata = {"backend": args.backend, "spp": total, "frame_spp": args.spp,
                "color_space": "XYZ", "max_depth": args.depth, "rule": args.rule,
                "input_family": args.family, "frames": records, "relative_noise": values}
    (args.out/"room.pfm.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    preview(args.out, total)
    print(json.dumps({"spp": total, "relative_noise": values}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/preview"))
    parser.add_argument("--build", type=Path, default=Path("build"))
    parser.add_argument("--size", type=int, default=512)
    parser.add_argument("--spp", type=int, default=1024)
    parser.add_argument("--seed", type=int, default=203)
    parser.add_argument("--frames", type=int, default=16)
    parser.add_argument("--family", choices=["brendel", "gaussian"], default="brendel")
    parser.set_defaults(backend="dxr", depth=6, rule="full", resident=0)
    render(parser.parse_args())
