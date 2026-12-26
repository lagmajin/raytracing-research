"""Small integration test for tools/turntable.py; pass build/rt_render.exe first."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: turntable_cli.py path/to/rt_render.exe")
    exe = Path(sys.argv[1]).resolve()
    if not exe.is_file():
        raise SystemExit(f"renderer not found: {exe}")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        scene = root / "scene.rt"
        asset = root / "triangle.obj"
        asset.write_text("v -1 -1 0\nv 1 -1 0\nv 0 1 0\nf 1 2 3\n", encoding="ascii")
        original = ("size 8 8\n"
                    "camera 0 0 3  0 0 0  0 1 0  40 # keep camera comment\n"
                    "focus 3\naperture 0.05\n"
                    "material white diffuse 0.8 0.8 0.8\n"
                    "obj white triangle.obj\n")
        scene.write_text(original, encoding="ascii")
        output = root / "frames"
        result = subprocess.run([
            sys.executable, str(ROOT / "tools" / "turntable.py"), str(scene),
            "--exe", str(exe), "--out-dir", str(output), "--frames", "4",
            "--start-deg", "13", "--sweep-deg", "360", "--spp", "1",
            "--seed", "71", "--depth", "2"], capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        assert scene.read_text(encoding="ascii") == original
        metadata = [json.loads((output / f"frame_{i:04d}.camera.json").read_text(encoding="utf-8"))
                    for i in range(4)]
        assert [item["angle_deg"] for item in metadata] == [13, 103, 193, 283]
        assert [item["seed"] for item in metadata] == [71, 72, 73, 74]
        assert all(item["target"] == [0.0, 0.0, 0.0] and item["up"] == [0.0, 1.0, 0.0]
                   and item["fov_deg"] == 40 for item in metadata)
        positions = [item["eye"] for item in metadata]
        assert len({tuple(position) for position in positions}) == 4
        assert all(abs(sum(value*value for value in position) - 9) < 1e-10 for position in positions)
        assert all((output / f"frame_{i:04d}.pfm").stat().st_size > 12 for i in range(4))
        assert all((output / f"frame_{i:04d}.camera.json").is_file() for i in range(4))
        # Scene-relative OBJ lookup is preserved by placing temporary scenes next to the source.
        assert asset.is_file()
        collision = subprocess.run([
            sys.executable, str(ROOT / "tools" / "turntable.py"), str(scene),
            "--exe", str(exe), "--out-dir", str(output), "--frames", "1"],
            capture_output=True, text=True)
        assert collision.returncode != 0
        (output / "frame_0000.pfm").unlink()
        (output / "frame_0000.camera.json").unlink()
        sidecar = output / "frame_0000.pfm.json"
        original = sidecar.read_bytes()
        result = subprocess.run(collision.args, capture_output=True)
        assert result.returncode != 0 and sidecar.read_bytes() == original
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
