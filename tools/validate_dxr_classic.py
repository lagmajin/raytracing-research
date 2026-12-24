"""Small DXR 1.1 hardware, CPU and Mitsuba comparison."""
import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path

from reference import metrics, read_pfm

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dxr", type=Path, default=ROOT / "build-dxr-3060-fixed/rt_dxr.exe")
    p.add_argument("--cpu", type=Path, default=ROOT / "build-x64/rt_render.exe")
    p.add_argument("--python", type=Path, default=Path(sys.executable))
    p.add_argument("--out", type=Path, default=ROOT / "out/dxr3060")
    p.add_argument("--spp", type=int, default=256)
    p.add_argument("--reference-spp", type=int, default=1024)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    report = dict(platform=platform.platform(), spp=args.spp, reference_spp=args.reference_spp,
                  seed=42, reference_seed=19, depth=8, scenes={})
    for name in ("cornell", "specular", "triangles"):
        scene = ROOT / "scenes" / (name + ".rt")
        gpu, cpu, ref = (args.out / (name + "-" + suffix + ".pfm") for suffix in ("gpu", "cpu", "mitsuba"))
        for exe, output in ((args.dxr, gpu), (args.cpu, cpu)):
            subprocess.run([str(exe), str(scene), str(output), str(args.spp), "42", "8"], check=True)
        subprocess.run([str(args.python), str(ROOT / "tools/reference.py"), "render", str(scene), str(ref),
                        "--spp", str(args.reference_spp), "--depth", "8", "--seed", "19"], check=True)
        g, c, r = map(read_pfm, (gpu, cpu, ref))
        stats = json.loads(Path(str(gpu) + ".json").read_text(encoding="utf-8"))
        entry = dict(gpu_vs_cpu=metrics(g, c), gpu_vs_mitsuba=metrics(g, r),
                     cpu_vs_mitsuba=metrics(c, r), gpu_stats=stats)
        report["scenes"][name] = entry
        print(name, "relative RMSE GPU/CPU", entry["gpu_vs_cpu"]["relative_rmse"],
              "GPU/Mitsuba", entry["gpu_vs_mitsuba"]["relative_rmse"],
              "CPU/Mitsuba", entry["cpu_vs_mitsuba"]["relative_rmse"], flush=True)
        (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
