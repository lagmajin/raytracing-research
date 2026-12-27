"""Measure 1-spp seed batches for shared frame-wide jitter and IID sampling."""
import argparse
import json
import pathlib
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
from pfm import read_pfm


def render(exe, scene, root, tag, seed, spp, sampler):
    output = root / f"{tag}.pfm"
    command = [str(exe), str(scene), str(output), str(spp), str(seed), "1", sampler,
               "--denoise-aov", str(output) + "-guide"]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"{command}: {result.stdout}\n{result.stderr}")
    return read_pfm(str(output) + "-guide.albedo.pfm")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rt_render", type=pathlib.Path)
    parser.add_argument("--passes", type=int, default=16)
    parser.add_argument("--reference-spp", type=int, default=256)
    args = parser.parse_args()
    if args.passes < 2 or args.reference_spp < args.passes:
        parser.error("need at least 2 passes and reference-spp >= passes")
    exe = args.rt_render.resolve()

    with tempfile.TemporaryDirectory(prefix="shared-jitter-progressive-") as temp:
        root = pathlib.Path(temp)
        scene = root / "horizontal-edge.rt"
        scene.write_text("""size 32 32
camera 0 0 4 0 0 0 0 1 0 45
material surface diffuse 1 1 1
quad surface -2 -0.0517767 0 4 0 0 0 -3 0
""", encoding="ascii")

        shared_reference, shared_raster, iid = [], [], []
        for seed in range(1, args.passes + 1):
            sr = render(exe, scene, root, f"shared-reference-{seed}", seed, 1,
                        "--camera-shared-jitter")
            sh = render(exe, scene, root, f"shared-raster-{seed}", seed, 1,
                        "--camera-shared-jitter-raster")
            np.testing.assert_array_equal(sr, sh, err_msg=f"shared jitter raster seed {seed}")
            shared_reference.append(sr)
            shared_raster.append(sh)
            iid.append(render(exe, scene, root, f"iid-{seed}", seed, 1, "--camera-iid"))

        shared = np.stack(shared_reference)
        independent = np.stack(iid)
        # Store a resumable sum and sample count. Combining two 8-pass batches
        # must reproduce the same normalized estimate on this binary guide.
        split = args.passes // 2
        sum_a = shared[:split].sum(axis=0, dtype=np.float64)
        sum_b = shared[split:].sum(axis=0, dtype=np.float64)
        full_sum = shared.sum(axis=0, dtype=np.float64)
        resumed = (sum_a + sum_b) / args.passes
        full = full_sum / args.passes
        np.testing.assert_array_equal(resumed, full)

        ref = render(exe, scene, root, "iid-high-spp-reference", 9281,
                     args.reference_spp, "--camera-iid")
        edge_row = 16
        region = slice(4, 28)
        shared_coverage = shared[:, edge_row, region, 0]
        iid_coverage = independent[:, edge_row, region, 0]
        shared_image, iid_image = full, independent.mean(axis=0)
        print(json.dumps({
            "passes": args.passes,
            "reference_spp": args.reference_spp,
            "shared_offset_coverage_by_pass": shared_coverage.mean(axis=1).tolist(),
            "shared_mean_coverage": float(shared_coverage.mean()),
            "shared_mean_within_frame_row_std": float(shared_coverage.std(axis=1).mean()),
            "iid_mean_coverage": float(iid_coverage.mean()),
            "iid_mean_within_frame_row_std": float(iid_coverage.std(axis=1).mean()),
            "shared_mse_vs_high_spp": float(np.mean((shared_image-ref)**2)),
            "iid_mse_vs_high_spp": float(np.mean((iid_image-ref)**2)),
            "resume_max_abs_difference": float(np.max(np.abs(resumed-full))),
            "note": "external accumulation only; rt_render has no progressive history/resume format"
        }, indent=2))


if __name__ == "__main__":
    main()
