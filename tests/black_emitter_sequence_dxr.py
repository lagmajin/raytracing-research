"""Keep black-emitter shadow visibility in temporal unit-light sequences."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def main():
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="dxr-black-emitter-sequence-") as temp:
        root = Path(temp)
        scene = (
            "size 8 8\n"
            "camera 0 0 4 0 0 0 0 1 0 36\n"
            "material matte diffuse .7 .7 .7\n"
            "material lamp light 0 0 0\n"
            "object receiver\nquad matte -2 -2 0 4 0 0 0 4 0\n"
            "object blocker\nquad matte -.65 -.65 1 1.3 0 0 0 1.3 0\n"
        )
        for index in range(4):
            x = -1.5 + index * .8
            scene += f"object light{index}\nquad lamp {x} .2 2 .3 0 0 0 -.3 0\n"
        source = root / "scene.rt"
        source.write_text(scene, encoding="ascii")
        levels = root / "levels.txt"
        levels.write_text("1 1 1 1\n" * 6, encoding="ascii")
        prefix = root / "frame"
        result = subprocess.run(
            [str(exe), str(source), str(prefix), "4", "314", "2",
             "--sequence", str(levels), "full", "0"],
            capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stderr)

        for frame in range(6):
            image = root / f"frame{frame}.pfm"
            assert image.is_file(), image
            data = image.read_bytes()
            payload = data[data.index(b"-1.0\n") + len(b"-1.0\n"):]
            values = struct.unpack("<" + "f" * (len(payload) // 4), payload)
            assert any(value != 0 for value in values), frame

        stats = json.loads(Path(str(prefix) + ".json").read_text(encoding="utf-8"))
        assert stats["shadow_rays"] > 0, stats
        assert stats["zero_skipped"] == 0, stats
    print("black-emitter temporal sequence preserved shadow visibility")


if __name__ == "__main__":
    main()
