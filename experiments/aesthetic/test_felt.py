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

    blocked = render("felt-walk", scene=split)
    assert blocked[:, 33:36].mean() < .01*across[:, 33:36].mean()

    # A one-edge probe cannot reach the illuminated half from the second
    # strip. Reverse the ordering to exercise signed offsets in both directions.
    vertices, faces = [], []
    for i in range(41):
        for y in (0, 1):
            vertices.append(f"v {(i-20)*.0006} {y*.08-.04} 0")
            vertices.append(f"vt {i/40} {y}")
        if i:
            j = 2*i-1
            for ids in ((j, j+2, j+1), (j+1, j+2, j+3)):
                faces.append("f "+" ".join(f"{k}/{k}" for k in ids))
    def strips(order, style):
        (folder/"split.obj").write_text("\n".join(vertices+order)+"\n")
        return render(style, scene=split)
    earlier = strips(faces, "felt-shell")
    walked = strips(faces, "felt-walk")
    reverse = strips(faces[::-1], "felt-walk")
    print("multi-edge", *(image[:, 35:38].mean() for image in (earlier, walked, reverse)))
    assert earlier[:, 35:38].mean() < .1*walked[:, 35:38].mean()
    assert walked[:, 35:38].mean() > .001
    assert abs(reverse[:, 35:38].mean()/walked[:, 35:38].mean()-1) < .05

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
        tiled = render("felt-local", flags+["--quarter-indirect", "--coherent-pairs",
                                            "--cost-shadow", "--shadow-tiles"])
        assert abs(a.mean()-tiled.mean()) < .03*a.mean()
        adaptive = render("felt-local", flags+["--albedo-budget", "--coherent-pairs"])
        assert abs(a.mean()-adaptive.mean()) < .03*a.mean()
        table = folder/"tiles.raw"
        table.write_bytes(bytes([1, 3, 2, 2]))
        guided = render("felt-local", flags+["--indirect-tiles", table, "--coherent-pairs"])
        assert abs(a.mean()-guided.mean()) < .03*a.mean()
        gpu = render("felt-local", flags+["--gpu-tiles", "--coherent-pairs"])
        assert abs(a.mean()-gpu.mean()) < .03*a.mean()
        tiny = SCENE.replace("size 64 16", "size 13 9")
        table.write_bytes(bytes([2]))
        # A single partial tile cannot exchange slots. It must match a
        # constant file table exactly and must not include the pilot in RGB.
        np.testing.assert_array_equal(
            render("felt-local", flags+["--gpu-tiles"], tiny),
            render("felt-local", flags+["--indirect-tiles", table], tiny))
        # Exercise a partial thread group, odd pass count and pilot together.
        summed = ["--batch-passes", "3", "--gpu-tiles"]
        expected = render("felt-local", summed, tiny)
        unsupported = subprocess.run([renderer, src, out, "8", "42", "2", "--gpu-sum"],
                                     capture_output=True, text=True)
        assert unsupported.returncode and "--gpu-sum" in unsupported.stderr
        probe = subprocess.run([renderer, src, out, "512", "42", "2", *summed, "--gpu-sum"],
                               capture_output=True, text=True)
        if "requires shader FP64 support" not in probe.stderr:
            assert probe.returncode == 0, probe.stderr
            np.testing.assert_array_equal(expected, read_pfm(out))
        table.write_bytes(bytes([1, 2, 2, 2]))
        for spp, invalid in (("32", ["--indirect-tiles", table]),
                             ("32", ["--gpu-tiles", "--quarter-indirect"]),
                             ("28", ["--gpu-tiles"]),
                             ("28", ["--albedo-budget"]),
                             ("32", ["--albedo-budget", "--quarter-indirect"]),
                             ("30", ["--quarter-indirect"]),
                             ("32", ["--quarter-indirect", "--half-indirect"]),
                             ("32", ["--shadow-tiles"])):
            result = subprocess.run([renderer, src, out, spp, "42", "2", *flags, *invalid],
                                    capture_output=True, text=True)
            assert result.returncode and invalid[0] in result.stderr, result.stderr
        (folder/"split.obj").write_text("\n".join(vertices+faces)+"\n")
        for option in ("--compact-faces", "--compact-mesh"):
            packed = render("felt-walk", [option, *flags], scene=split)
            assert abs(packed[:, 35:38].mean()/walked[:, 35:38].mean()-1) < .15


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for renderer in sys.argv[1:]:
            check(renderer, Path(tmp))
