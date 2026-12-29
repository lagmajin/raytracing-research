"""Compare single-frame Studio transport variants against matching 48 spp PFMs."""
import argparse
import json
import os
from pathlib import Path
import statistics
import sys

import numpy as np

from studio_service import Studio
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from pfm import read_pfm

MODES = {"base": {}, "stochastic": {"STOCHASTIC": "1"},
         "first": {"STOCHASTIC": "first"}, "area": {"AREA": "1"}, "guard": {"AREA": "guard"},
         "ears": {"EARS": "1"}, "compact": {"EARS": "compact"},
         "surface": {"SURFACE": "1"}, "gradient": {"SURFACE": "gradient"},
         "surface-stats": {"SURFACE": "stats"}, "gradient-stats": {"SURFACE": "gradient-stats"},
         "window": {"WINDOW": "1"}, "window-stats": {"WINDOW": "stats"},
         "both": {"AREA": "guard", "EARS": "compact"}}


def compare_pairs(args, api):
    # Use the same native scene and ordinary shadow shader for all runs.
    # The research shader has no rough glass or indirect-filter variant.
    for key in list(os.environ):
        if key.startswith("RT_STUDIO_"):
            del os.environ[key]
    output = args.output / f"pair-{api}.pfm"
    for variant in ("ref", "off", "fixed", "mutual", "fixed-stats", "mutual-stats"):
        os.environ["RT_STUDIO_PAIR"] = "off" if variant == "ref" else variant
        with Studio(api, args.scene, output, 48 if variant == "ref" else 12) as studio:
            studio.render()
            image = read_pfm(output, dtype=np.float32)
            if not np.isfinite(image).all():
                raise ValueError(variant)
            if variant == "ref":
                reference = image
                continue
            if variant.endswith("-stats"):
                packed = image[:, :, 2].astype(np.int64)
                tested = int((packed & 4095).sum())
                connected = int((packed >> 12).sum())
                if not 0 <= connected <= tested:
                    raise ValueError(variant)
                print(json.dumps(dict(api=api, mode=variant, tested=tested,
                                      connected=connected)), flush=True)
                continue
            gpu = [studio.trace()["gpu_ms"] for _ in range(args.repeat)]
            studio.render(yaw=.05)
            studio.render()
            if not np.array_equal(image, read_pfm(output, dtype=np.float32)):
                raise ValueError(f"history leaked into {variant}")
            err = image.astype(np.float64) - reference
            print(json.dumps(dict(api=api, mode=variant, gpu=gpu, median=statistics.median(gpu),
                                  rmse=np.sqrt(np.mean(err**2)), startup=studio.ready["startup_ms"])),
                  flush=True)


def compare(args, api):
    ref = read_pfm(args.reference / f"ref-{api}.pfm", dtype=np.float32)
    for mode in args.modes:
        for key in list(os.environ):
            if key.startswith("RT_STUDIO_"):
                del os.environ[key]
        os.environ.update(RT_STUDIO_NORMAL="1", RT_STUDIO_GLASS="1")
        os.environ.update({"RT_STUDIO_" + k: v for k, v in MODES[mode].items()})
        output = args.output / f"{mode}-{api}.pfm"
        with Studio(api, args.scene, output, 12) as studio:
            studio.render()
            image = read_pfm(output, dtype=np.float32)
            if image.shape != ref.shape or not np.isfinite(image).all():
                raise ValueError(output)
            if mode.endswith("-stats"):
                counts = image.sum(axis=(0, 1), dtype=np.float64)
                if not (0 <= counts[2] <= counts[1] <= counts[0]):
                    raise ValueError(counts)
                names = ("eligible", "roulette", "terminated") if mode == "window-stats" else (
                    "attempts", "hits", "interpolated")
                print(json.dumps(dict(api=api, mode=mode, **dict(zip(names, counts)))), flush=True)
                continue
            timings = [studio.trace() for _ in range(args.repeat)]
            studio.render(yaw=.05)
            studio.render()
            if not np.array_equal(image, read_pfm(output, dtype=np.float32)):
                raise ValueError(f"history leaked into {output}")
        err = (image.astype(np.float64) - ref)**2
        h, w = err.shape[:2]
        roi = err[int(.59*h):int(.98*h), int(.01*w):int(.24*w)]
        # Floor contact under the left robot. Positive excess is a diagnostic,
        # not a physical test for transmission through an opaque blocker.
        contact = (image - ref)[int(.89*h):int(.96*h), int(.04*w):int(.22*w)]
        gpu = [t["gpu_ms"] for t in timings]
        row = dict(api=api, mode=mode, gpu=gpu, median=statistics.median(gpu),
                   total=statistics.median(t["total_ms"] for t in timings),
                   rmse=np.sqrt(err.mean()), foreground=np.sqrt(roi.mean()),
                   right_hair=np.sqrt(err[int(.35*h):int(.47*h), int(.62*w):int(.66*w)].mean()),
                   p9999=float(np.quantile(np.max(np.abs(image-ref), axis=2), .9999)),
                   max_error=float(np.max(np.abs(image-ref))),
                   contact_rmse=np.sqrt(np.mean(contact.astype(np.float64)**2)),
                   contact_positive=np.maximum(contact, 0).mean(dtype=np.float64),
                   startup=studio.ready["startup_ms"])
        if mode == "base":
            row["matches_previous"] = bool(np.array_equal(
                image, read_pfm(args.reference / f"base-{api}.pfm", dtype=np.float32)))
        print(json.dumps(row, allow_nan=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pairs", action="store_true", help="generate 48 spp reference and compare pairings")
    parser.add_argument("--repeat", type=int, default=7)
    parser.add_argument("--api", nargs="+", default=["dxr", "vulkan"], choices=["dxr", "vulkan"])
    parser.add_argument("--modes", nargs="+", default=list(MODES), choices=list(MODES))
    args = parser.parse_args()
    for api in args.api:
        if args.pairs:
            compare_pairs(args, api)
        else:
            compare(args, api)
