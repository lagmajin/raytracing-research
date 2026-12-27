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
    def render(style, flags=(), scene=SCENE):
        src.write_text(scene.format(style=style))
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
    # A shared edge coincides with the blocker. Local facets cannot carry
    # lighting across this boundary, even with within-face diffusion.
    split = SCENE.replace("quad sheet -.1 -.1 0 .2 0 0 0 .2 0", "obj sheet split.obj")
    (folder/"split.obj").write_text("""v 0 -.1 0
v 0 .1 0
v -.1 0 0
v .1 0 0
vt .5 0
vt .5 1
vt 0 .5
vt 1 .5
f 1/1 2/2 3/3
f 2/2 1/1 4/4
""")
    isolated = render("felt-diffusion", scene=split)
    across = render("felt-shell", scene=split)
    print("seam", isolated[:, 33:36].mean(), across[:, 33:36].mean())
    # Near the blocker the shadow origin offset can admit tiny leaks.
    assert isolated[:, 33:36].mean() < .01*across[:, 33:36].mean()
    assert across[:, 33:36].mean() > .01*local[:, :24].mean()

    # The projection must not jump to an almost touching disconnected sheet.
    (folder/"split.obj").write_text("""v -.0001 -.1 0
v -.0001 .1 0
v -.1 0 0
v .1 0 0
v .0001 -.1 0
v .0001 .1 0
vt .5 0
vt .5 1
vt 0 .5
vt 1 .5
f 1/1 2/2 3/3
f 6/2 5/1 4/4
""")
    separated = render("felt-shell", scene=split)
    assert separated[:, 33:36].mean() < .01*across[:, 33:36].mean()

    coat = SCENE.replace("sheet fabric", "sheet varnish")
    pine = render("pine-coat", scene=coat)
    plain = render("coat", scene=coat)
    assert pine[:, :24, 0].mean() > plain[:, :24, 0].mean()
    assert pine[:, :24, 2].mean() < plain[:, :24, 2].mean()
    wall = render("measured-paint")
    assert wall[:, :24].mean() > 0 and not np.allclose(wall, old)

    slab = SCENE.split("material black")[0]+"""contact-geometry sheet
quad sheet -.1 .1 -THICK .2 0 0 0 -.2 0
material rear light 40 40 40
quad rear -.01 -.01 -.05 .02 0 0 0 .02 0
"""
    thin, thick, beyond = [render("felt-shell", scene=slab.replace("THICK", t)).mean()
                           for t in (".001", ".01", ".035")]
    print("rear light", thin, thick, beyond)
    assert thin > 2*thick > 0 and beyond == 0
    if "dxr" in Path(renderer).stem.lower():
        # No emission accessible by BSDF hits on the black screen.
        flags = ["--batch-passes", "2"]
        a = render("felt-local", flags)
        b = render("felt-local", flags+["--half-indirect"])
        assert abs(a.mean()-b.mean()) < .03*a.mean()
        fast = render("felt-local", flags+["--half-indirect", "--coherent-pairs", "--cost-shadow"])
        assert abs(a.mean()-fast.mean()) < .03*a.mean()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for renderer in sys.argv[1:]:
            check(renderer, Path(tmp))
