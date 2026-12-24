"""Compare dense GPU hit masks for each OMM level to non-OMM geometry."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default="build-agility/rt_omm_probe.exe")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tiles", type=int, choices=range(1, 17), default=1)
    parser.add_argument("--wrap", action="store_true")
    parser.add_argument("--uv-scale", type=int, choices=range(1, 17), default=2)
    parser.add_argument("--alpha-pattern", choices=("mixed", "checker", "threshold", "opaque", "transparent"), default="mixed")
    args = parser.parse_args()
    rows = []
    with tempfile.TemporaryDirectory(prefix="omm-levels-") as temp:
        def render(mode, level):
            path = Path(temp) / "hits.bin"
            output = subprocess.check_output([args.exe, mode, "--level", str(level),
                "--tiles", str(args.tiles), *(["--wrap"] if args.wrap else []),
                "--uv-scale", str(args.uv_scale), "--alpha-pattern", args.alpha_pattern,
                *([] if args.tiles > 4 else ["--dense"]),
                "--dump", str(path)], text=True)
            fields = dict(item.split("=", 1) for item in output.strip().split())
            return path.read_bytes(), fields
        reference, _ = render("--texture-no-omm", 1)
        for level in range(6):
            mask, fields = render("--texture", level)
            if len(mask) != len(reference):
                raise ValueError("Hit mask length mismatch")
            mismatches = sum(a != b for a, b in zip(mask, reference))
            if mismatches:
                raise ValueError(f"Level {level}: {mismatches} GPU mismatches")
            rows.append(dict(level=level, rays=len(mask), mismatches=mismatches,
                candidates=int(fields["candidates"]), input_bytes=int(fields["input_bytes"]),
                array_prebuild_bytes=int(fields["array_bytes"]),
                cpu_near_cutoff=int(fields["cpu_near_cutoff"])))
    args.output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
