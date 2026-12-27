"""Small transport probes for the Bedroom material switches."""
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from bedroom_effects import read_pfm, save_pfm


def check(renderer, folder):
    scene, output = folder/"layer.rt", folder/"layer.pfm"

    def render(text, spp=256):
        scene.write_text(text)
        subprocess.run([renderer, scene, output, str(spp), "42", "4"], check=True,
                       stdout=subprocess.DEVNULL)
        rgb = read_pfm(output)
        assert np.isfinite(rgb).all() and rgb.min() >= 0
        return rgb.mean(axis=2)

    save_pfm(folder/"black.pfm", np.zeros((16, 16, 3)))
    pane = """size 224 16
camera -.7 0 1 0 0 0 0 1 0 1.5
material pane light 1 1 1
albedo-map pane black.pfm
surface-detail pane glazing
quad pane -2 -2 0 4 0 0 0 4 0
material stripe light 10 10 10
quad stripe .6995 1 1 .001 0 0 0 -2 0
"""
    stripe = render(pane, 128).mean(axis=0)
    active = np.flatnonzero(stripe > .15)
    peaks = np.split(active, np.flatnonzero(np.diff(active) > 1)+1)
    print(renderer, "glazing peaks", [(a[0], a[-1]) for a in peaks if len(a)])
    assert len(peaks) == 2 and min(map(len, peaks)) >= 2
    assert .32 < stripe[peaks[1]].max() < .5
    save_pfm(folder/"white.pfm", np.ones((16, 16, 3)))
    furnace = pane.split("material stripe")[0].replace("black.pfm", "white.pfm")+"env 1 1 1\n"
    np.testing.assert_allclose(render(furnace, 8), 1, atol=1e-4)

    plane = """size 32 24
camera 0 0 1 0 0 0 0 1 0 9
material floor diffuse .65 .65 .65
quad floor -2 -2 0 4 0 0 0 4 0
"""
    room = plane+"""env 1 1 1
material wall diffuse .2 .2 .2
quad wall 0 -.5 0 0 1 0 0 0 .08
"""
    base = render(room)
    contact = render(room+"contact-shadow floor\n")
    print("contact ratio", contact[:, 15:17].mean()/base[:, 15:17].mean())
    assert contact[:, 15:17].mean() < .93*base[:, 15:17].mean()
    np.testing.assert_allclose(contact[:, :6], base[:, :6], atol=1e-6)
    wood = plane.replace("diffuse .65 .65 .65", "varnish .44 .22 .08 .28")
    light = "material lamp light 5 5 5\nquad lamp -.2 .2 2 .4 0 0 0 -.4 0\n"
    coat = render(wood+light+"surface-detail floor coat\n")
    plain = render(wood+light+"surface-detail floor wood\n")
    print("coat peak ratio", coat.mean()/plain.mean())
    assert coat.mean() > 1.08*plain.mean()

    weave = plane.replace("diffuse .65 .65 .65", "fabric .6 .6 .6 .38")
    weave += "surface-detail floor weave\nmaterial lamp light 5 5 5\n"
    across = render(weave.replace("0 0 1 0 0 0 0 1 0 9", "1.5 0 1 0 0 0 0 1 0 2")+
                    "quad lamp -1.6 .1 1 .2 0 0 0 -.2 0\n")
    along = render(weave.replace("0 0 1 0 0 0 0 1 0 9", "0 1.5 1 0 0 0 -1 0 0 2")+
                   "quad lamp -.1 -1.4 1 .2 0 0 0 -.2 0\n")
    print("weave ratio", across.mean()/along.mean())
    assert across.mean() > 1.25*along.mean()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for executable in sys.argv[1:]:
            check(executable, Path(tmp))
