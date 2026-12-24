"""Compare recorded local RIS against a measured light-tree NEE baseline."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from bench_restir_gpu import read_pfm
from bench_ris_equal_quality import compare


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--exe", default="build-agility/rt_dxr.exe")
    p.add_argument("--ris-data", type=Path, required=True)
    p.add_argument("--scene", default="scenes/many_lights.rt")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    data = json.loads(a.ris_data.read_text(encoding="utf-8-sig"))
    source = next(r for r in data["results"] if r["scene"] == a.scene)
    # The source benchmark uses fixed reference seeds 940001 and 940002.
    rows = [r for r in source["rows"] if r["candidates"] != 0]
    seeds = sorted({r["seed"] for r in rows})
    spp_values = sorted({r["spp"] for r in rows})
    tree_rows = []
    with tempfile.TemporaryDirectory(prefix="ris-tree-") as directory:
        image = Path(directory) / "image.pfm"

        def render(seed, spp, tree, resident=0):
            cmd = [a.exe, a.scene, str(image), str(spp), str(seed), "4",
                   "--no-stats", "--static-no-stats"]
            if tree:
                cmd += ["--light-sampling", "tree"]
            if resident:
                cmd += ["--resident", str(resident)]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
            pixels = read_pfm(image)
            if not np.isfinite(pixels).all():
                raise ValueError("Nonfinite render")
            stats = json.loads(Path(str(image)+".json").read_text())
            return pixels, np.asarray(stats["resident_ms"])

        ra, _ = render(940001, data["reference_spp"], False)
        rb, _ = render(940002, data["reference_spp"], False)
        for seed in seeds:
            for spp in spp_values:
                pixels, times = render(seed, spp, True, data["resident"])
                tree_rows.append(dict(seed=seed, spp=spp, candidates=0,
                    gpu_ms=float(np.median(times[:, 0])), wall_ms=float(np.median(times[:, 1])),
                    mse_cross=float(np.mean((pixels-ra)*(pixels-rb)))))
    targets = [int(t) for t in source["targets"]]
    result = dict(scene=a.scene, reference_spp=data["reference_spp"],
        ris_data=str(a.ris_data), baseline="light-tree NEE", rows=tree_rows,
        targets=compare(rows+tree_rows, targets, np.random.default_rng(1842)))
    a.output.write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
