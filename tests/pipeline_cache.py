"""GPU smoke test for per-process pipeline persistence and failure recovery."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--shaders", type=Path)
    args = parser.parse_args()
    scene = Path(__file__).resolve().parents[1]/"scenes/transport_light_mix.rt"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = root/"pipelines"
        target = root/"frame.pfm"
        cmd = [args.exe, scene]
        if args.shaders:
            shaders = args.shaders
            cmd += [shaders/"nri_gbuffer.vert.spv", shaders/"nri_gbuffer.frag.spv",
                    "--position-mode", "ray-plane", "--direct-shadow",
                    shaders/"nri_hybrid_direct_shadow.comp.spv", target,
                    "--no-visibility", "--resident-frames", "2", "--area-samples", "4",
                    "--indirect-bounces", "2", "--indirect-samples", "2"]
        else:
            cmd += [target, "2", "42", "5"]

        def render(*options):
            target.unlink(missing_ok=True)
            subprocess.run(cmd + list(options), check=True, capture_output=True)
            return target.read_bytes()

        baseline = render("--pipeline-cache-dir", store, "--no-pipeline-cache")
        assert not store.exists()
        opts = ("--pipeline-cache-dir", store)
        assert render(*opts) == baseline
        entries = list(store.glob("*.bin"))
        if not entries:
            print("No driver cache data available. Persistence not exercised.")
            return
        stamps = [p.stat().st_mtime_ns for p in entries]
        assert render(*opts) == baseline
        assert [p.stat().st_mtime_ns for p in entries] == stamps
        for p in entries:
            data = bytearray(p.read_bytes())
            data[-1] ^= 1
            p.write_bytes(data)
        assert render(*opts) == baseline
        for p in entries:
            assert p.stat().st_size > 32
            p.write_bytes(b"short")
        assert render(*opts) == baseline
        assert all(p.stat().st_size > 32 for p in entries)
        blocked = root/"not-a-directory"
        blocked.write_bytes(b"keep")
        assert render("--pipeline-cache-dir", blocked) == baseline
        assert blocked.read_bytes() == b"keep"
        print(len(entries), "pipeline entries, identical images and recovery OK")


if __name__ == "__main__":
    main()
