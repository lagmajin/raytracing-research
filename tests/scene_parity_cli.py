"""Exercise CPU/Mitsuba parity reports on old, solid and converted-PLY scenes."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "check_scene_parity.py"
PLY_TOOL = ROOT / "tools" / "ply_to_rt.py"


def parity(exe, scene, prefix):
    subprocess.run([sys.executable, str(CLI), str(scene), "--cpu", str(exe), "--output", str(prefix),
                    "--width", "24", "--spp", "1", "--reference-spp", "1", "--seed", "5",
                    "--depth", "3"], check=True, stdout=subprocess.DEVNULL)
    report = json.loads(Path(str(prefix) + ".json").read_text(encoding="utf-8"))
    assert report["size"]["width"] == 24 and report["size"]["aspect_preserved"]
    assert all(report["finite_images"].values())
    metric = report["comparisons"]["cpu_vs_mitsuba"]
    assert metric["finite"] and (metric["relative_l2"] is None or metric["relative_l2"] >= 0)
    assert "stochastic" in report["interpretation"]
    assert all(Path(path).is_file() for path in report["images"].values())


def main(exe):
    if importlib.util.find_spec("numpy") is None or importlib.util.find_spec("mitsuba") is None:
        print("scene_parity_cli: numpy or Mitsuba 3 is unavailable; skipped")
        return 77
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        for name in ("cornell.rt", "solids.rt"):
            source = ROOT / "scenes" / name
            before = source.read_bytes()
            parity(exe, source, folder / name.removesuffix(".rt"))
            assert source.read_bytes() == before, "parity command modified its input scene"

        ply = folder / "sample.ply"
        ply.write_text("\n".join(("ply", "format ascii 1.0", "element vertex 4",
            "property float z", "property float x", "property float y", "element face 1",
            "property list uchar int vertex_indices", "end_header", "0 -.8 0", "0 .8 0",
            "0 .8 1.4", "0 -.8 1.4", "4 0 1 2 3", "")), encoding="ascii")
        generated = folder / "from-ply.rt"
        subprocess.run([sys.executable, str(PLY_TOOL), str(ply), str(generated), "--size", "48", "32"],
                       check=True, stdout=subprocess.DEVNULL)
        parity(exe, generated, folder / "ply")

        unsupported = folder / "unsupported.rt"
        unsupported.write_text("size 8 8\ncamera 0 0 3 0 0 0 0 1 0 40\n"
            "material complex ggxauto .7 .7 .7 .3\nsphere complex 0 0 0 1\n", encoding="ascii")
        result = subprocess.run([sys.executable, str(CLI), str(unsupported), "--cpu", str(exe),
            "--output", str(folder / "unsupported"), "--width", "8"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert result.returncode == 2 and "Mitsuba reference does not support" in result.stderr
    print("scene parity CLI checks passed")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: scene_parity_cli.py build/rt_render.exe")
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
