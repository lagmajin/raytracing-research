"""A vertical black screen blocks a small source over half a textile."""
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from bedroom_effects import read_pfm

SCENE = """size 64 16
camera 0 0 .2 0 0 0 0 1 0 5
material sheet fabric .7 .7 .7 .38
surface-detail sheet {style}
quad sheet -.1 -.1 0 .2 0 0 0 .2 0
material black diffuse 0 0 0
quad black 0 -.1 0 0 .2 0 0 0 .03
material light light 3000 3000 3000
quad light -.051 .001 .05 .002 0 0 0 -.002 0
"""


def check(renderer, folder):
    src, out = folder/"split.rt", folder/"probe.pfm"
    def render(style, flags=()):
        src.write_text(SCENE.format(style=style))
        subprocess.run([renderer, src, out, "512", "42", "2", *flags],
                       check=True, stdout=subprocess.DEVNULL)
        image = read_pfm(out)
        assert np.isfinite(image).all() and image.min() >= 0
        return image

    old = render("woven-pile")
    local = render("felt-local")
    spread = render("felt-diffusion")
    print(renderer, "lit", old[:, :24].mean(), local[:, :24].mean(),
          "shadow", local[:, 33:36].mean(), spread[:, 33:36].mean(), spread[:, -8:].mean())
    assert not np.allclose(old, local)
    assert local[:, 33:36].max() == 0
    assert spread[:, 33:36].mean() > .01*local[:, :24].mean()
    assert spread[:, -8:].mean() < .005*local[:, :24].mean()
    if "dxr" in Path(renderer).stem.lower():
        # No emission accessible by BSDF hits on the black screen.
        flags = ["--batch-passes", "2"]
        a = render("felt-local", flags)
        b = render("felt-local", flags+["--half-indirect"])
        assert abs(a.mean()-b.mean()) < .03*a.mean()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for renderer in sys.argv[1:]:
            check(renderer, Path(tmp))
