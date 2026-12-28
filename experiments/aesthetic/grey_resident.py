"""Compare cold starts, resident draws and transfer queues. Use a fixed scene."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api", choices=["dxr", "vk"])
    parser.add_argument("build", type=Path)
    parser.add_argument("scene", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=False, parents=True)
    vk = args.api == "vk"
    shaders = args.build / "nri-shaders"
    exe = args.build / "Release" / ("rt_nri_vk_gbuffer_probe.exe" if vk else "rt_dxr.exe")
    common = [exe, args.scene]
    if vk:
        common += [shaders/"nri_gbuffer.vert.spv", shaders/"nri_gbuffer.frag.spv",
                   "--position-mode", "ray-plane", "--direct-shadow",
                   shaders/"nri_hybrid_direct_shadow.comp.spv"]
    modes = {"single": [], "setup": ["--pipeline-setup"],
             "resident": ["--resident-frames" if vk else "--batch-passes", "3"]}
    modes["pipeline"] = modes["resident"] + modes["setup"] + ([] if vk else ["--async-readback"])
    modes["copy"] = modes["pipeline"] + ["--copy-queue"]
    results = {key: [] for key in modes}
    hashes = {}
    for order in [list(modes), list(reversed(modes))] * 2:
        for key in order:
            output = args.out / (key+".pfm")
            flags = ["--no-visibility", "--allow-ambiguous-edges"] if vk else [
                "4", "42", "10", "--compact-mesh", "--rr-depth", "4", "--no-stats"]
            cmd = common + [output] + flags + modes[key]
            start = time.perf_counter()
            proc = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, text=True)
            elapsed = 1000 * (time.perf_counter()-start)
            digest = hashlib.sha256(output.read_bytes()).hexdigest()
            group = "single" if vk or key in ("single", "setup") else "sum"
            if hashes.setdefault(group, digest) != digest:
                raise RuntimeError(f"{key} differs from {group} reference")
            results[key].append(elapsed)
            with (args.out/"runs.jsonl").open("a") as log:
                print(json.dumps(dict(mode=key, command=list(map(str, cmd)), ms=elapsed,
                                      sha256=digest, stdout=proc.stdout)), file=log)
            print(key, round(elapsed, 2), digest[:12], flush=True)
    print({key: round(median(times), 2) for key, times in results.items()})


if __name__ == "__main__":
    main()
