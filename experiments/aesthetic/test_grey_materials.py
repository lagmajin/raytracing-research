"""Backlit leaf and wood finish smoke checks on CPU and DXR."""
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from grey_room import read_pfm

SCENE = """size 24 24
camera 0 0 2 0 0 0 0 1 0 30
material sample varnish .6 .8 .4 .3
quad sample -1 -1 0 2 0 0 0 2 0
material light light 4 4 4
quad light -1 -1 -1 2 0 0 0 2 0
"""


def check(exe, folder):
    def render(detail, scene=SCENE):
        src, out = folder/"test.rt", folder/"image.pfm"
        src.write_text(scene + (f"surface-detail sample {detail}\n" if detail else ""))
        subprocess.run([exe, src, out, "256", "42", "3"], check=True, stdout=subprocess.DEVNULL)
        rgb = read_pfm(out)
        assert np.isfinite(rgb).all() and rgb.min() >= 0
        return rgb

    assert render("").max() == 0
    transmitted = render("thin-leaf").mean((0, 1))
    print(exe, "leaf", transmitted)
    assert transmitted[1] > transmitted[0] > transmitted[2] > 0
    front = SCENE.replace("-1 -1 -1 2 0 0 0 2 0", "-1 1 3 2 0 0 0 -2 0")
    coat = render("pine-coat", front)
    satin = render("satin-wood", front)
    assert satin.mean() > 0 and not np.array_equal(satin, coat)
    return transmitted


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        if len(sys.argv) < 2:
            raise SystemExit("pass the CPU and/or DXR renderer")
        results = [check(exe, Path(tmp)) for exe in sys.argv[1:]]
        for result in results[1:]:
            np.testing.assert_allclose(result, results[0], rtol=.03)
