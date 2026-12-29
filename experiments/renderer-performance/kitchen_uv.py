"""Issue 129: resident CPU timings and exact PFM checks on Kitchen."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("exe", type=Path)
parser.add_argument("scene", type=Path)
parser.add_argument("--cache", action="store_true")
args = parser.parse_args()
exe, scene, cache = args.exe, args.scene, args.cache
mismatch = False
modes = {"full": [], "deferred": ["--defer-hit"], "material": ["--material-uv"]}
if cache:
    modes = {"deferred": ["--defer-hit"], "faces": ["--defer-hit", "--cache-faces"],
             "light": ["--defer-hit", "--cache-light-geometry"],
             "both": ["--defer-hit", "--cache-faces", "--cache-light-geometry"],
             "all": ["--material-uv", "--cache-faces", "--cache-light-geometry"]}
with tempfile.TemporaryDirectory() as tmp:
    image = Path(tmp)/"kitchen.pfm"
    for seed in (101, 202):
        order = list(modes) if seed == 101 else list(reversed(modes))
        reference = None
        for eager in ((False,) if cache else (False, True)):
            counts = None
            for mode in order:
                cmd = [exe, scene, image, "8", str(seed), "6", "--workers", "12",
                       "--sah-bins", "16", "--avx2", "--resident", "5", *modes[mode]]
                if eager:
                    cmd.append("--eager-shadows")
                subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
                data = json.loads(image.with_suffix(".pfm.json").read_text())
                row = {k:data[k] for k in ("width","height","resident_ms","primary_rays",
                    "bounce_rays","shadow_rays","skipped_shadow_rays","resolved_hits","resolved_uvs")}
                row.update(seed=seed, eager=eager, mode=mode,
                           sha256=hashlib.sha256(image.read_bytes()).hexdigest())
                rays = tuple(row[k] for k in ("primary_rays", "bounce_rays", "shadow_rays",
                                              "skipped_shadow_rays"))
                if reference is None:
                    reference = row["sha256"]
                if counts is None:
                    counts = rays
                if row["sha256"] != reference or rays != counts:
                    mismatch = True
                    print("Mismatch", seed, eager, mode, file=sys.stderr)
                print(json.dumps(row), flush=True)
if mismatch:
    raise SystemExit("Review image hashes and ray counts before adoption")
