"""Run end-to-end comparisons with independent Mitsuba references."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from reference import metrics, read_pfm

p = argparse.ArgumentParser()
p.add_argument("--dxr", action="store_true")
p.add_argument("--out", default="out/validation")
p.add_argument("--spp", type=int, default=256)
p.add_argument("--ref-spp", type=int, default=1024)
args = p.parse_args()
out = Path(args.out)
out.mkdir(parents=True, exist_ok=True)
results = {}
for scene in ("cornell", "specular", "triangles", "fog"):
    path = f"scenes/{scene}.rt"
    ref = out / f"{scene}_ref.pfm"
    subprocess.run([sys.executable, "tools/reference.py", "render", path, str(ref),
                    "--spp", str(args.ref_spp), "--seed", "19"], check=True)
    truth = read_pfm(ref)
    results[scene] = {}
    backends = ["cpu"] + (["dxr"] if args.dxr and scene != "fog" else [])
    for backend in backends:
        exe = "build/rt_render.exe" if backend == "cpu" else "build/rt_dxr.exe"
        image = out / f"{scene}_{backend}.pfm"
        subprocess.run([exe, path, str(image), str(args.spp), "42", "8"], check=True)
        result = metrics(read_pfm(image), truth)
        results[scene][backend] = result
        # Broad smoke threshold for these fixed scenes and sample counts.
        if args.spp >= 256 and args.ref_spp >= 1024 and result["relative_rmse"] > 0.15:
            raise RuntimeError(f"{scene} {backend}: unexpected error {result}")
(out / "report.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
print(json.dumps(results, indent=2))
