"""GPU smoke test for probe-7 ID sidecars; pass rt_dxr and rt_aov executables."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

try:
    import numpy as np
    from PIL import Image
except ImportError:
    raise SystemExit(77)

ROOT = Path(__file__).resolve().parents[1]


def run(command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise AssertionError(result.stderr or result.stdout or f"command failed: {command}")
    return result


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: dxr_id_aov_cli.py path/to/rt_dxr path/to/rt_aov")
    dxr, cpu = (Path(value).resolve() for value in sys.argv[1:])
    with tempfile.TemporaryDirectory(prefix="dxr-id-aov-") as temporary:
        root = Path(temporary)
        scene = root / "scene.rt"
        scene.write_text("\n".join((
            "size 32 24",
            "camera 0 0 5  0 0 0  0 1 0  45",
            "material red diffuse .8 .1 .1",
            "material blue diffuse .1 .2 .8",
            "object hero",
            "sphere red -.8 0 0 .9",
            "object floor",
            "quad blue -2 -1 -1  4 0 0  0 2 0",
            "object hero",
            "sphere blue .9 .1 -.2 .65",
            "")), encoding="utf-8")
        cpu_prefix = root / "cpu"
        run([str(cpu), str(scene), str(cpu_prefix)])
        for suffix, extra in (("inline", []), ("compact", ["--compact-faces"])):
            output = root / f"{suffix}.pfm"
            run([str(dxr), str(scene), str(output), "4", "987", "5",
                 "--probe", "7", "--no-stats", "--resident", "1", *extra])
            metadata = json.loads(Path(str(output) + ".json").read_text(encoding="utf-8"))
            assert metadata["primitive_count"] == 3
            assert metadata["primitive_objects"] == ["hero", "floor", "hero"]
            assert metadata["primitive_materials"] == [0, 1, 1]
            assert metadata["materials"] == ["red", "blue"]
            raw_path = Path(str(output) + ".aov.raw")
            pixel_count = 32 * 24
            assert raw_path.stat().st_size == pixel_count * 64
            raw = np.fromfile(raw_path, dtype="<f4")
            assert np.isfinite(raw).all()
            motion_yz = raw[12 * pixel_count:].reshape((pixel_count, 4))[:, 1:3]
            assert np.all(motion_yz == 0), "probe-7 raw motion fields must stay zero"
            for kind in ("primitive", "material"):
                cpu_ids = Path(str(cpu_prefix) + f".{kind}.u32le").read_bytes()
                dxr_ids = Path(str(output) + f".{kind}.u32le").read_bytes()
                assert dxr_ids == cpu_ids, f"{suffix}: CPU and DXR {kind} IDs differ"
                option, name = (("--object-name", "hero") if kind == "primitive"
                                else ("--material-name", "blue"))
                matte = root / f"{suffix}-{kind}.png"
                run([sys.executable, str(ROOT / "tools" / "id_matte.py"), str(output),
                     option, name, "--output", str(matte)])
                assert np.array(Image.open(matte).convert("L")).max() == 255
        opacity = root / "opacity.pfm"
        opacity.write_bytes(b"PF\n1 1\n-1.0\n" + struct.pack("<3f", 0, 0, 0))
        alpha_scene = root / "alpha-scene.rt"
        alpha_scene.write_text("\n".join((
            "size 8 8", "camera 0 0 3 0 0 0 0 1 0 45", "material matte diffuse .5 .5 .5",
            f"opacity-map {opacity.name}", "sphere matte 0 0 0 1", "")), encoding="utf-8")
        rejected_output = root / "alpha.pfm"
        rejected = subprocess.run([str(dxr), str(alpha_scene), str(rejected_output), "1", "9", "2",
                                   "--probe", "7", "--no-stats", "--resident", "1"],
                                  capture_output=True, text=True)
        assert rejected.returncode != 0 and "ordinary opaque inline surface" in rejected.stderr
        assert not Path(str(rejected_output) + ".primitive.u32le").exists()
    print("DXR probe-7 ID AOV passed: CPU parity, compact-face parity, object/material matte, raw compatibility")


if __name__ == "__main__":
    main()
