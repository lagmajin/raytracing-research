"""STL conversion, malformed input and actual CPU/DXR rendering."""
from pathlib import Path
import math
import struct
import subprocess
import sys
import tempfile

TOOL = Path(__file__).resolve().parents[1] / "tools" / "stl_to_rt.py"


def convert(*args, ok=True):
    result = subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True)
    assert (result.returncode == 0) == ok, result.stderr
    return result


def main():
    cpu = Path(sys.argv[1]).resolve()
    dxr = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ascii_path = root / "model-ascii.stl"
        ascii_path.write_text("""solid triangle
facet normal 0 0 1
 outer loop
  vertex -1 -1 0
  vertex 1 -1 0
  vertex 0 1 0
 endloop
endfacet
endsolid triangle
""", encoding="ascii")
        binary_path = root / "model-binary.stl"
        record = struct.pack("<12fH", 0, 0, 1, -1, -1, 0, 1, -1, 0, 0, 1, 0, 3)
        binary_path.write_bytes(b"solid binary header".ljust(80, b"\0") + struct.pack("<I", 1) + record)
        aa = convert(ascii_path, "-", "--shapes-only", "--scale", "2", "--translate", "1", "0", "-2")
        bb = convert(binary_path, "-", "--shapes-only", "--scale", "2", "--translate", "1", "0", "-2")
        assert aa.stdout == bb.stdout
        assert aa.stdout.startswith("triangle stl_mesh -1 -2 -2 4 0 0 2 4 0")
        assert "attributes" in bb.stderr
        scene = root / "model.rt"
        convert(ascii_path, scene, "--size", "32", "32")
        assert scene.read_text().count("triangle stl_mesh ") == 1
        old = scene.read_bytes()
        convert(binary_path, scene, ok=False)
        assert scene.read_bytes() == old
        convert(binary_path, scene, "--force", "--size", "32", "32")
        assert scene.read_bytes() == old
        convert(ascii_path, ascii_path, "--force", ok=False)
        for exe in (cpu, dxr):
            if exe is None:
                continue
            output = root / (exe.stem + ".pfm")
            flags = ["--no-stats", "--compact-mesh"] if exe == dxr else []
            result = subprocess.run([str(exe), str(scene), str(output), "4", "17", "2", *flags], capture_output=True, text=True)
            assert result.returncode == 0, result.stderr
            magic, dims, scale, raw = output.read_bytes().split(b"\n", 3)
            assert (magic, dims, float(scale)) == (b"PF", b"32 32", -1.0)
            values = struct.unpack("<3072f", raw)
            assert all(map(math.isfinite, values)) and any(x > 0 for x in values)
        bad = root / "bad.stl"
        for payload in (binary_path.read_bytes()[:-1],
                        b"solid x\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nendsolid x\n",
                        ascii_path.read_bytes().replace(b"vertex 0 1 0", b"vertex nan 1 0"),
                        ascii_path.read_bytes() + b"extra\n"):
            bad.write_bytes(payload)
            convert(bad, scene, "--force", ok=False)
            assert scene.read_bytes() == old


if __name__ == "__main__":
    main()
