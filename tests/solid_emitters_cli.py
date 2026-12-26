"""Verify the area measure of triangle emitters against a rectangle of equal area."""
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

N = 32
BASE = f"""size {N} {N}
camera 0 .9 2.75 0 0 0 0 1 0 26
material wall diffuse .7 .6 .5
material lamp light 10 12 14
quad wall -6 0 6 12 0 0 0 0 -12
"""
QUAD = "quad lamp -.5 1.75 -.5 1 0 0 0 0 1\n"
FIRST = "triangle lamp -.5 1.75 -.5 1 0 0 0 0 1\n"
SECOND = "triangle lamp .5 1.75 .5 -1 0 0 0 0 -1\n"
BOX = "box lamp 0 1.8 0 1 .1 1\n"
CYLINDER = "cylinder lamp 0 1.8 0 .6 .1 12\n"


def run(exe, directory, dxr):
    scene = directory / "lamp.rt"
    image = directory / "lamp.pfm"

    def render(shape, policy="uniform", extra=()):
        scene.write_text(BASE + shape)
        opts = ["--no-stats"] if dxr else ["--single8", "--stream-pack", "--sah-sparse"]
        subprocess.run([exe, scene, image, "144", "4027", "3", "--camera-strata",
                        "--light-sampling", policy, *extra, *opts],
                       stdout=subprocess.DEVNULL, check=True)
        buf = image.read_bytes().split(b"\n", 3)[3]
        values = struct.unpack(f"<{N*N*3}f", buf)
        assert all(map(math.isfinite, values)) and min(values) >= 0
        return sum(values)/len(values), buf

    reference = render(QUAD)[0]
    assert reference > 0
    a = render(FIRST)[0]
    b = render(SECOND)[0]
    assert abs((a+b)/reference-1) < .025, (a, b, reference)
    assert .35 < a/reference < .65 and .35 < b/reference < .65
    for policy in ["uniform", "power", "spatial", "tree", "grid"]:
        pair, pixels = render(FIRST+SECOND, policy)
        assert abs(pair/reference-1) < .025, (reference, pair, policy)
        if dxr:
            assert pixels == render(FIRST+SECOND, policy, ["--compact-mesh"])[1], policy
        else:
            folded, _ = render(FIRST+SECOND, policy, ["--fold", "--cache-light-geometry"])
            assert abs(folded/reference-1) < .025
    # The lower cap alone is nearly the same area as the quad. Side walls
    # add a small positive contribution, while the back face must stay dark.
    for light in [BOX, CYLINDER]:
        value = render(light, "power", ["--compact-mesh"] if dxr else [])[0]
        assert .94 < value/reference < 1.22, (light, value, reference)
    print("mean radiance", dict(quad=reference, first=a, second=b, pair=pair))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        run(Path(sys.argv[1]).resolve(), Path(temp), "--dxr" in sys.argv[2:])
