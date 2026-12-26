"""Isolate interreflection from the side walls and from other patches with shared paths."""
import argparse
import json
from pathlib import Path
import shutil

import numpy as np

from spectral_benchmark import render
from spectral_metrics import difference
from spectral_scene import NAMES, SOURCES, inputs, patch_masks


def control(out, build, backend, spp, seeds, workers, depth):
    metadata = json.loads((out / "inputs.json").read_text(encoding="utf-8"))
    if metadata.get("objects"):
        raise ValueError("wall controls require the diffuse room without the spheres")
    nm, _, _, weights, rho = inputs(out / "data", metadata["family"])
    # Spectrally flat materials match the original Y under the broad source.
    neutral = weights["broad"][:, 1] @ rho
    size = metadata["size"]
    mask = patch_masks(size)["grey"]
    report = []
    for case, columns in {"all_colored": [], "grey_walls": [2, 3],
                          "grey_patches": [0, 1], "all_grey": [0, 1, 2, 3]}.items():
        directory = out / "controls" / case
        directory.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out / "room.rt", directory / "room.rt")
        r = rho.copy()
        r[:, columns] = neutral[columns]
        means = []
        for source in SOURCES:
            np.savetxt(directory / f"{source}-full.txt", np.column_stack((nm, weights[source], r)),
                       fmt="%.17g", header="nm X Y Z " + " ".join(NAMES), comments="")
            samples = []
            for seed in seeds:
                image, _ = render(build, directory, directory, backend, depth,
                                  source, "full", spp, seed, workers)
                samples.append(image[mask].mean(axis=0))
            means.append(np.array(samples))
        a, b = means
        result = {"case": case, "spp": spp, "seeds": seeds, "backend": backend, "depth": depth,
                  "delta_e": float(difference(a.mean(axis=0), b.mean(axis=0))),
                  "individual": difference(a, b).tolist(),
                  "delta_xyz": (b-a).mean(axis=0).tolist()}
        report.append(result)
        print(case, result["delta_e"], result["individual"], flush=True)
    (out / "controls" / f"{backend}-d{depth}.json").write_text(json.dumps(report, indent=2),
                                                              encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/spectral"))
    parser.add_argument("--build", type=Path, default=Path("build"))
    parser.add_argument("--backend", choices=["cpu", "dxr"], default="dxr")
    parser.add_argument("--spp", type=int, default=8192)
    parser.add_argument("--seeds", type=int, nargs="+", default=[67, 101, 151])
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--depth", type=int, default=6)
    args = parser.parse_args()
    control(args.out, args.build, args.backend, args.spp, args.seeds, args.workers, args.depth)
