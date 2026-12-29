"""Paired GPU measurements. Run on a single GPU with a native studio scene."""
import argparse
import json
import os
from pathlib import Path
from statistics import median

import numpy as np

from studio_auto import draw

FEATURES = ("LIGHT_MAP", "ROULETTE", "WORLD", "SPATIAL", "AUTO", "LENS")


SEQUENCE_FEATURES = ("STOP", "WIDE", "INDEPENDENT", "GRAPH", "BVNDF", "FIBER", "LINKS", "BOUNCE")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--spp", type=int, default=48)
    parser.add_argument("--features", nargs="+", choices=FEATURES+SEQUENCE_FEATURES, default=FEATURES)
    parser.add_argument("--frames", type=int, default=1, help="static subframes per dispatch sequence")
    parser.add_argument("--api", choices=("dxr","vulkan"))
    parser.add_argument("--pairs", type=int, default=2)
    args = parser.parse_args()
    if args.api=="vulkan" and set(args.features)=={"GRAPH"}:
        parser.error("Work Graphs require DXR")
    if args.pairs < 1 or args.spp < 1:
        parser.error("positive pairs and spp required")
    if not 1 <= args.frames <= 64:
        parser.error("--frames must be in 1..64")
    os.environ["RT_STUDIO_FRAMES"] = str(args.frames)
    args.directory.mkdir(exist_ok=True, parents=True)
    for k in ("NRC", "PT", "HITS", "RAYS", "GLOSS_COUNTS", "GUIDE", "DEEP", "PACE", "STAGES", "LINEAR"):
        os.environ.pop("RT_STUDIO_"+k, None)
    os.environ.update(RT_STUDIO_QUIET="1", RT_STUDIO_SCHEDULE="1", RT_STUDIO_NATIVE="1")
    for api in ((args.api,) if args.api else ("dxr", "vulkan")):
        if api=="vulkan" and set(args.features)=={"GRAPH"}:
            continue
        ratios = []
        for pair in range(args.pairs):
            times = {}
            images = {}
            for variant in (("base", "test") if pair % 2 == 0 else ("test", "base")):
                for name in FEATURES+SEQUENCE_FEATURES:
                    key = "RT_STUDIO_"+name
                    if variant == "test" and name in args.features:
                        os.environ[key] = "1"
                    else:
                        os.environ.pop(key, None)
                path = args.directory/f"{api}-{variant}-{pair}.pfm"
                try:
                    times[variant], image = draw(api, args.scene, path, "wave", args.spp)
                    images[variant] = image
                    del image
                except RuntimeError as error:
                    print(json.dumps(dict(failed=str(path), error=str(error))), flush=True)
            rmse = None
            if len(times) == 2:
                delta = images["test"].astype(np.float64) - images["base"]
                rmse = float(np.sqrt(np.mean(delta*delta)))
                del delta
                ratios.append(times["test"]/times["base"])
            print(json.dumps(dict(api=api, pair=pair, gpu_ms=times, spp=args.spp, frames=args.frames,
                                  features=args.features, linear_rmse=rmse)), flush=True)
        if not ratios:
            raise RuntimeError("no completed pair for "+api)
        print(json.dumps(dict(api=api, ratios=ratios, median_ratio=median(ratios),
                              complete=len(ratios)==args.pairs)), flush=True)


if __name__ == "__main__":
    main()
