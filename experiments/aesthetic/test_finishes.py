"""Run with rt_render and optionally rt_dxr. A black base isolates the neutral lobes."""
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from bedroom_effects import read_pfm


def check(renderer, folder):
    scene = folder / "probe.rt"
    image = folder / "probe.pfm"
    values = []
    for kind in ("diffuse 0 0 0", "fabric 0 0 0 .5", "varnish 0 0 0 .25"):
        scene.write_text(f"""size 32 24
camera 0 0 3 0 0 0 0 1 0 25
material sample {kind}
material lamp light 4 4 4
quad sample -4 -4 0 8 0 0 0 8 0
quad lamp -4 2 4 8 0 0 0 -4 0
""")
        subprocess.run([renderer, scene, image, "128", "42", "2"], check=True)
        rgb = read_pfm(image)
        assert np.isfinite(rgb).all() and rgb.min() >= 0
        values.append(rgb.mean())
    print(renderer, values)
    assert values[0] == 0 < values[1] < values[2]
    return values


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        reference = check(sys.argv[1], Path(folder))
        for renderer in sys.argv[2:]:
            np.testing.assert_allclose(check(renderer, Path(folder)), reference, rtol=.06)
