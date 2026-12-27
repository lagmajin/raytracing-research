"""Cross-process cloth cache and sparse page regression checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from test_felt import SCENE


def check(renderer, folder):
    cache = folder/"cache"
    env = dict(os.environ, RT_CLOTH_CACHE=str(cache))
    src, out = folder/"cloth.rt", folder/"cloth.pfm"
    slab = SCENE.split("material black")[0].format(style="felt-walk")
    # Exercise the last record of one page and first record of the next.
    slab = slab.replace("quad sheet", "material dummy diffuse .1 .1 .1\n" +
                        "".join(f"quad dummy {i+1} 1 -2 .1 0 0 0 .1 0\n" for i in range(255)) +
                        "object sheetA\nquad sheet")
    slab += """object sheetA
quad sheet -.1 .1 -.01 .2 0 0 0 -.2 0
material rear light 40 40 40
quad rear -.01 -.01 -.05 .02 0 0 0 .02 0
cloth-rear-bounds on
"""

    def run(scene, hit):
        src.write_text(scene)
        subprocess.run([renderer, src, out, "64", "42", "2"], env=env, check=True,
                       stdout=subprocess.DEVNULL)
        meta = json.loads(out.with_suffix(".pfm.json").read_text())
        assert meta["cloth_rear_cache_hit"] is hit
        return out.read_bytes(), meta["bounce_rays"]

    cold = run(slab, False)
    assert cold == run(slab, True)
    payload, = cache.glob("*/bounds.bin")
    assert cold[0] == run(slab.replace("bounds on", "bounds off"), False)[0]
    run(slab.replace("camera 0", "camera .001"), True)
    shifted = slab.replace("-.01 .2", "-.001 .2")
    assert run(shifted, False)[0] != cold[0]
    separated = slab.replace("object sheetA", "object sheetB", 1)
    assert run(separated, False)[0] != cold[0]
    assert run(separated, True)[0] == run(separated.replace("bounds on", "bounds off"), False)[0]
    data = bytearray(payload.read_bytes())
    data[-9] ^= 1
    payload.write_bytes(data)
    assert run(slab, False) == cold
    assert payload.read_bytes() == data
    vertices = ("v 0 -.1 0\nv 0 .1 0\nv -.1 0 0\nv .1 0 0\n"
                "vt .5 0\nvt .5 1\nvt 0 .5\nvt 1 .5\n")
    (folder/"left.obj").write_text(vertices + "f 1/1 2/2 3/3\n")
    (folder/"right.obj").write_text(vertices + "f 2/2 1/1 4/4\n")
    sheet = SCENE.format(style="felt-walk").replace(
        "quad sheet -.1 -.1 0 .2 0 0 0 .2 0",
        "object sheetA\nobj sheet left.obj\nobj sheet right.obj") + "cloth-rear-bounds on\n"
    cold = run(sheet, False)
    assert cold == run(sheet, True)
    # A traversal budget changes no cached geometry or connectivity.
    assert cold == run(sheet+"cloth-walk-edges 160\n", True)
    assert cold == run(sheet+"cloth-walk-edges auto\n", True)
    info = json.loads(out.with_suffix(".pfm.json").read_text())
    assert info["cloth_walk_auto"] and info["cloth_walk_edges"] == 48
    def insert(lines):
        return sheet.replace("obj sheet right.obj", lines + "\nobj sheet right.obj")

    moved = insert("material dummy diffuse .1 .1 .1\nquad dummy 2 1 -2 .1 0 0 0 .1 0")
    assert run(moved, True) == run(moved.replace("bounds on", "bounds off"), False)
    assert run(insert("object sheetB"), False)[0] != cold[0]
    # Force the absolute index escape in both directions.
    (folder/"gap.obj").write_text("".join(
        f"v {i} 0 0\nv {i+.25} 0 0\nv {i} .25 0\nf -3 -2 -1\n" for i in range(2,132)))
    spaced = insert("obj sheet gap.obj")
    assert run(spaced, False) == run(spaced, True) == run(spaced.replace("bounds on", "bounds off"), False)
    if "dxr" in Path(renderer).stem.lower():
        # Cross both the sparse page and JSON output block boundaries.
        prefix = "material blank diffuse .1 .1 .1\n" + "".join(
            f"quad blank {i} 1 -2 .1 0 0 0 .1 0\n" for i in range(1,4098))
        mixed = sheet.replace("object sheetA", prefix+"object sheetA")
        assert run(mixed, True) == run(mixed.replace("bounds on", "bounds off"), False)
        meta = json.loads(out.with_suffix(".pfm.json").read_text())
        assert meta["primitive_objects"] == [""]*4097 + ["sheetA"]*4
        assert 0 < meta["cloth_slot_bytes"] < meta["primitive_count"]*4
    print(renderer, "cloth cache passed")


if __name__ == "__main__":
    for renderer in sys.argv[1:]:
        with tempfile.TemporaryDirectory() as tmp:
            check(renderer, Path(tmp))
