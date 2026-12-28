"""CPU scheduling probe for issue 77. Run from repo root with rt_render path."""
import csv
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

writer = csv.writer(sys.stdout)
writer.writerow(["scene", "workers", "chunk", "trial", "render_ms"])
rng = random.Random(77)
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "frame.pfm"
    odd = Path(tmp) / "odd.rt"
    odd.write_text(Path("scenes/transport_light_mix.rt").read_text().replace("size 96 64", "size 97 65"))
    for scene in (odd, Path("scenes/cornell_256.rt")):
        baseline = None
        for workers in (1, 4, 8):
            modes = [1, 0, 4, 16]
            for trial in range(-1, 5):
                if trial >= 0:
                    rng.shuffle(modes)
                for chunk in modes:
                    cmd = [sys.argv[1], scene, out, "2", "42", "4",
                           "--workers", str(workers), "--tile", "16"]
                    if chunk != 1:
                        cmd += ["--task-chunk", str(chunk)]
                    log = subprocess.check_output(cmd, text=True)
                    stats = dict(re.findall(r"([a-z_]+)=([0-9.e+-]+)", log))
                    result = (out.read_bytes(), stats["primary"], stats["bounce"], stats["shadow"])
                    if baseline is None:
                        baseline = result
                    if result != baseline:
                        raise RuntimeError(f"image or ray counts differ: {cmd}")
                    if trial >= 0:
                        writer.writerow([scene.stem, workers, chunk, trial, stats["render_ms"]])
