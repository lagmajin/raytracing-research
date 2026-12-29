"""Compare complete and deferred hit attributes with paired render seeds."""
import hashlib
import json
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path


def run(exe, scene, image, seed, deferred, eager):
    command = [str(exe), str(scene), str(image), "32", str(seed), "6", "--workers", "1"]
    if deferred:
        command.append("--defer-hit")
    if eager:
        command.append("--eager-shadows")
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    elapsed = float(re.search(r"render_ms=([0-9.]+)", result.stdout).group(1))
    return elapsed, hashlib.sha256(image.read_bytes()).hexdigest()


def main():
    exe = Path(sys.argv[1]).resolve()
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        image = Path(temp) / "frame.pfm"
        for name in ("cornell", "many_lights", "specular"):
            scene = Path("scenes") / (name + ".rt")
            for eager in (False, True):
                run(exe, scene, image, 11, False, eager)
                for seed in (101, 202, 303, 404, 505):
                    for deferred in (False, True, True, False):
                        ms, digest = run(exe, scene, image, seed, deferred, eager)
                        rows.append(dict(scene=name, eager=eager, seed=seed,
                                         deferred=deferred, ms=ms, sha256=digest))
                    if len({x["sha256"] for x in rows[-4:]}) != 1:
                        raise ValueError((name, seed, eager, "images differ"))
                subset = [x for x in rows if x["scene"] == name and x["eager"] == eager]
                print(name, eager, *(statistics.median(x["ms"] for x in subset if x["deferred"] == d)
                                     for d in (False, True)), file=sys.stderr)
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
