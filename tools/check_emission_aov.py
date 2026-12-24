"""Check integrated emission AOV against beauty and an optional independent tracer."""
import argparse
import json
import math
import statistics
import struct
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(args, check=True):
    return subprocess.run([str(x) for x in args], check=check, capture_output=True, text=True)


def read_pfm(path):
    with path.open("rb") as f:
        assert f.readline() == b"PF\n"
        w, h = map(int, f.readline().split())
        scale = float(f.readline())
        assert abs(scale) == 1
        data = f.read()
    values = struct.unpack(("<" if scale < 0 else ">") + str(w * h * 3) + "f", data)
    stride = w * 3
    rows = [values[y * stride:(y + 1) * stride] for y in range(h)]
    return w, h, tuple(v for row in reversed(rows) for v in row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("renderer", type=Path)
    parser.add_argument("--reference", type=Path, help="optional oidn_emission executable")
    parser.add_argument("--bench", type=int, default=0, help="alternating blocks of 7 resident renders per mode")
    args = parser.parse_args()
    renderer = args.renderer.resolve()
    reference = args.reference.resolve() if args.reference else None
    scene = ROOT / "scenes" / "cornell.rt"
    with tempfile.TemporaryDirectory(prefix="emission-aov-") as temp:
        d = Path(temp)

        def render(mode, name, depth=5, resident=0):
            pfm = d / (name + ".pfm")
            raw = d / (name + ".raw")
            cmd = [renderer, scene, pfm, 16, 42, depth, "--camera-sobol", "--path-sobol"]
            if mode:
                cmd += ["--emission-aov", raw]
            if resident:
                cmd += ["--resident", resident]
            run(cmd)
            return pfm, raw

        for depth in (1, 5):
            base, _ = render(False, "base", depth)
            aov, raw = render(True, "aov", depth)
            assert base.read_bytes() == aov.read_bytes(), "beauty changed"
            w, h, beauty = read_pfm(aov)
            emission = struct.unpack("<" + str(w * h * 3) + "f", raw.read_bytes())
            assert all(math.isfinite(e) and 0 <= e <= b + 1e-5 for e, b in zip(emission, beauty))
            assert any(e > 0 for e in emission)
            if reference:
                ref = d / "reference.raw"
                run([reference, scene, 16, 42, ref])
                assert ref.read_bytes() == raw.read_bytes(), "independent AOV mismatch"
            print(f"depth {depth}: {w}x{h}, beauty identical, emission valid")

        rejected = run([renderer, scene, d / "bad.pfm", 16, 42, 5, "--camera-sobol",
                        "--path-sobol", "--emitter-cv", "--emission-aov", d / "bad.raw"], check=False)
        assert rejected.returncode != 0, "CV should be rejected"

        samples = [[], []]
        for block in range(args.bench):
            for mode in ((0, 1) if block % 2 == 0 else (1, 0)):
                pfm, _ = render(mode, f"bench-{block}-{mode}", resident=7)
                stats = json.loads(Path(str(pfm) + ".json").read_text())
                samples[mode].append(statistics.median(stats["resident_ms"]))
        if args.bench:
            print("block medians ms, baseline:", samples[0])
            print("block medians ms, AOV:", samples[1])
            print("median paired AOV/baseline ratio:",
                  statistics.median(b / a for a, b in zip(*samples)))


if __name__ == "__main__":
    main()
