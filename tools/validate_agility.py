"""Check the Agility preview backend and compare it with the traditional path."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from reference import metrics, read_pfm


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", default="build-agility")
    parser.add_argument("--out", default="out/agility_validation")
    parser.add_argument("--spp", type=int, default=256)
    parser.add_argument("--reference-spp", type=int, default=1024,
                        help="Mitsuba samples per pixel, or 0 to skip")
    parser.add_argument("--max-relative-rmse", type=float, default=0.05)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    build = (root / args.build).resolve()
    out = (root / args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    def run(command, check=True):
        result = subprocess.run([str(x) for x in command], cwd=root, text=True, encoding="utf-8", errors="replace",
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print(result.stdout, end="")
        if check and result.returncode:
            raise RuntimeError(f"{command[0]} exited {result.returncode}")
        return result

    caps = run([build / "rt_dxr_caps.exe", "--require-dxr2"], check=False)
    if caps.returncode not in (0, 3):
        raise RuntimeError(f"Capability probe failed with exit code {caps.returncode}")
    supported = caps.returncode == 0
    report = {"dxr2_supported": supported, "capabilities": caps.stdout, "scenes": {}}
    exe = build / "rt_dxr_agility.exe"
    for scene in ("cornell", "specular", "triangles"):
        scene_path = root / "scenes" / f"{scene}.rt"
        classic = out / f"{scene}_classic.pfm"
        selected = out / f"{scene}_selected.pfm"
        common = [str(args.spp), "42", "8"]
        run([exe, scene_path, classic, *common])
        run([exe, scene_path, selected, *common, "--prefer-clustered"])
        classic_stats = json.loads(Path(str(classic) + ".json").read_text(encoding="utf-8"))
        selected_stats = json.loads(Path(str(selected) + ".json").read_text(encoding="utf-8"))
        diff = metrics(read_pfm(selected), read_pfm(classic))
        if supported:
            if selected_stats["backend"] != "DXR 2.0 clustered":
                raise RuntimeError(f"{scene}: clustered backend was not selected")
            if diff["relative_rmse"] is None or diff["relative_rmse"] > args.max_relative_rmse:
                raise RuntimeError(f"{scene}: unexpected image difference {diff}")
        elif selected_stats["backend"] != "DXR 1.1 inline" or diff["mse"] != 0:
            raise RuntimeError(f"{scene}: fallback differs from the traditional path")
        strict = run([exe, scene_path, out / f"{scene}_strict.pfm", *common, "--clustered"],
                     check=False)
        if supported and strict.returncode != 0:
            raise RuntimeError(f"{scene}: strict clustered rendering failed")
        missing_support = ("not supported" in strict.stdout or "Enable DXR preview failed" in strict.stdout)
        if not supported and (strict.returncode == 0 or not missing_support):
            raise RuntimeError(f"{scene}: strict mode did not report missing support")
        entry = {"classic": classic_stats, "selected": selected_stats, "image_difference": diff}
        if args.reference_spp > 0:
            ref = out / f"{scene}_mitsuba.pfm"
            run([sys.executable, root / "tools/reference.py", "render", scene_path, ref,
                 "--spp", str(args.reference_spp), "--depth", "8", "--seed", "19"])
            truth = read_pfm(ref)
            entry["classic_vs_mitsuba"] = metrics(read_pfm(classic), truth)
            entry["selected_vs_mitsuba"] = metrics(read_pfm(selected), truth)
            if args.spp >= 256 and args.reference_spp >= 1024:
                if entry["selected_vs_mitsuba"]["relative_rmse"] > 0.15:
                    raise RuntimeError(f"{scene}: unexpected Mitsuba difference")
        report["scenes"][scene] = entry
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Report written to {out / 'report.json'}")


if __name__ == "__main__":
    main()
