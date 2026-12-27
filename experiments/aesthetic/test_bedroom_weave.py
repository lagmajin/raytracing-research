"""Rotate the UVs alone and compare geometric visibility with a flat reference."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from bedroom_effects import read_pfm


def check(renderer, folder, batch=False):
    scene, out = folder/"probe.rt", folder/"image.pfm"

    def render(text, seed=42, passes=1, rr=False):
        scene.write_text(text)
        command = [renderer, scene, out, "64", str(seed), "4"]
        if passes > 1:
            command += ["--batch-passes", str(passes)]
        if rr:
            command += ["--rr-depth", "2"]
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
        image = read_pfm(out)
        assert np.isfinite(image).all() and image.min() >= 0
        if passes > 1:
            assert json.loads(out.with_suffix(".pfm.json").read_text())["batch_passes"] == passes
        return image

    fabric = """size 32 24
camera 1.5 0 1 0 0 0 0 1 0 2
material sheet fabric .6 .6 .6 .38
surface-detail sheet woven-uv
obj sheet sheet.obj
material lamp light 5 5 5
quad lamp -1.6 .1 1 .2 0 0 0 -.2 0
"""
    def textile(uv):
        (folder/"sheet.obj").write_text(
            "v -2 -2 0\nv 2 -2 0\nv 0 2 0\n"+
            "".join(f"vt {u} {v}\n" for u, v in uv)+"f 1/1 2/2 3/3\n")
        return render(fabric)

    horizontal = textile([(0, 0), (1, 0), (.5, 1)])
    pile = render(fabric.replace("woven-uv", "woven-pile"))
    print("pile/body", pile.mean()/horizontal.mean())
    assert .75 < pile.mean()/horizontal.mean() < .99
    vertical = textile([(1, 0), (1, 1), (0, .5)])
    # Preserve dP/du but shear dP/dv. A synthesized perpendicular weft
    # would ignore this change once the procedural thread pattern is filtered.
    skew = textile([(0, 0), (1, 0), (1.5, 1)])
    print("skew ratio", skew.mean()/horizontal.mean())
    assert abs(skew.mean()/horizontal.mean()-1) > .01
    collapsed = textile([(0, 0)]*3)
    np.testing.assert_array_equal(collapsed, render(fabric.replace("woven-uv", "fiber")))
    print(renderer, "UV ratio", horizontal.mean()/vertical.mean())
    assert horizontal.mean() > 1.35*vertical.mean()

    plane = """size 32 24
camera 0 0 1 0 0 0 0 1 0 9
material floor diffuse .65 .65 .65
quad floor -2 -2 0 4 0 0 0 4 0
env 1 1 1
material wall diffuse .2 .2 .2
quad wall 0 -.5 0 0 1 0 0 0 .08
"""
    physical = plane+"contact-geometry floor\n"
    legacy = render(plane+"contact-shadow floor\n")
    current = render(physical)
    np.testing.assert_array_equal(current, render(plane))
    assert current[:, 15:17].mean() < current[:, :4].mean()
    assert current[:, 15:17].mean() > legacy[:, 15:17].mean()
    print("contact", legacy[:, 15:17].mean(), current[:, 15:17].mean(), current[:, :4].mean())
    # A tilted vertex normal sees more of a grazing lamp than the face.
    (folder/"sheet.obj").write_text(
        "v -2 -2 0\nv 2 -2 0\nv 0 2 0\nvn -.6 0 .8\nf 1//1 2//1 3//1\n")
    grazing = """size 32 24
camera 0 0 1 0 0 0 0 1 0 2
material sheet diffuse .6 .6 .6
obj sheet sheet.obj
material lamp light 20 20 20
quad lamp -1 .1 .1 .2 0 0 0 -.2 0
"""
    unmasked = render(grazing)
    masked = render(grazing+"contact-geometry sheet\n")
    print("grazing", unmasked.mean(), masked.mean())
    assert 0 < masked.mean() < .6*unmasked.mean()
    if batch:
        reference = (current+render(physical, 43)+render(physical, 44))/3
        np.testing.assert_array_equal(render(physical, passes=3), reference.astype("f"))
        rr = sum(render(fabric, seed, rr=True) for seed in range(42, 45))/3
        np.testing.assert_array_equal(render(fabric, passes=3, rr=True), rr.astype("f"))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for renderer in sys.argv[1:]:
            check(renderer, Path(tmp), "dxr" in Path(renderer).stem.lower())
