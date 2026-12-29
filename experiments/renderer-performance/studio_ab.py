"""Compare renderer-only and cold process costs of the two studio light selectors."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time

from studio_auto import draw


def run(api, scene, directory, spp, selectors):
    directory.mkdir(parents=True, exist_ok=True)
    previous = os.environ.get("RT_STUDIO_LINEAR")
    try:
        for index, selector in enumerate(selectors):
            if selector == "linear":
                os.environ["RT_STUDIO_LINEAR"] = "1"
            else:
                os.environ.pop("RT_STUDIO_LINEAR", None)
            target = directory / f"{api}-{selector}-{spp}-{index}.pfm"
            start = time.perf_counter()
            ms, image = draw(api, scene, target, "wave", spp)
            seconds = time.perf_counter() - start
            del image
            print(json.dumps(dict(api=api, selector=selector, spp=spp, gpu_ms=ms,
                                  draw_seconds=seconds, file=str(target),
                                  bounce=os.getenv("RT_STUDIO_BOUNCE"),
                                  sha256=hashlib.sha256(target.read_bytes()).hexdigest())), flush=True)
    finally:
        if previous is None:
            os.environ.pop("RT_STUDIO_LINEAR", None)
        else:
            os.environ["RT_STUDIO_LINEAR"] = previous


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api", choices=("dxr", "vulkan"))
    parser.add_argument("scene", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--spp", type=int, default=48)
    parser.add_argument("--selectors", nargs="+", choices=("linear", "tree"),
                        default=("linear", "tree", "tree", "linear"))
    parser.add_argument("--junkshop-shot",action="store_true",
                        help="one independent native 12 spp shot with load-aware submissions")
    args = parser.parse_args()
    if args.junkshop_shot:
        if any("RT_STUDIO_"+k in os.environ for k in
               ("FRAMES","PACE","SLICE","BOUNCE","GRAPH","FIBER","LINKS","STAGES")):
            parser.error("remove conflicting studio sequence, pacing or shader overrides")
        os.environ.update(RT_STUDIO_FLOW="auto",RT_STUDIO_NATIVE="1",RT_STUDIO_LUT="1",
                          RT_STUDIO_INDIRECT="1",RT_STUDIO_TIMING="1",
                          RT_STUDIO_LOCAL="mask3:32" if args.api=="dxr" else "mask7:32")
        args.spp=12
        args.selectors=["tree"]
    del args.junkshop_shot
    if args.spp < 1:
        parser.error("positive spp required")
    run(**vars(args))
