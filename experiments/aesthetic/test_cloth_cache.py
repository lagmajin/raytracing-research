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
    assert not info["cloth_walk_cache_hit"]
    auto = sheet+"cloth-walk-edges auto\n"
    assert cold == run(auto, True)
    assert json.loads(out.with_suffix(".pfm.json").read_text())["cloth_walk_cache_hit"]
    assert cold == run(sheet+"cloth-walk-edges 12\n", True)
    fixed = json.loads(out.with_suffix(".pfm.json").read_text())
    assert not fixed["cloth_walk_cache_hit"] and fixed["cloth_walk_edges"] == 12
    sidecar, = cache.glob("*/walk-v1/limits.bin")
    damaged = bytearray(sidecar.read_bytes())
    damaged[0] ^= 1
    sidecar.write_bytes(damaged)
    assert cold == run(auto, True)
    fallback = json.loads(out.with_suffix(".pfm.json").read_text())
    assert not fallback["cloth_walk_cache_hit"] and fallback["cloth_walk_edges"] == 48
    assert sidecar.read_bytes() == damaged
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
    # A newly published parent should include limits on its very first auto run.
    fine = []
    for i in range(101):
        fine.extend([f"v {i*.00001} -.04 0", f"v {i*.00001} .04 0"])
    for i in range(1,201,2):
        fine.extend([f"f {i} {i+2} {i+1}", f"f {i+1} {i+2} {i+3}"])
    (folder/"dense.obj").write_text("\n".join(fine)+"\n")
    dense = auto.replace("obj sheet left.obj\nobj sheet right.obj", "obj sheet dense.obj")
    first = run(dense, False)
    assert first == run(dense+"material spare diffuse .1 .1 .1\n", True)
    cached = json.loads(out.with_suffix(".pfm.json").read_text())
    assert cached["cloth_walk_cache_hit"] and cached["cloth_walk_edges"] == 256
    # Changing sigma invalidates the limits alone. Reverting reuses the old profile.
    short = dense+"cloth-sigma-um sheet 100\n"
    small = run(short, True)
    info = json.loads(out.with_suffix(".pfm.json").read_text())
    assert not info["cloth_walk_cache_hit"] and info["cloth_walk_edges"] == 64
    assert small == run(short, True)
    assert json.loads(out.with_suffix(".pfm.json").read_text())["cloth_walk_cache_hit"]
    assert first == run(dense, True)
    assert json.loads(out.with_suffix(".pfm.json").read_text())["cloth_walk_edges"] == 256
    for widths in ("50 100", "100 50"):
        run(dense+f"cloth-sigma-um sheet {widths}\n", True)
        axis = json.loads(out.with_suffix(".pfm.json").read_text())
        assert axis["cloth_walk_cache_hit"] and axis["cloth_walk_edges"] == 64
    diagonal = short+"cloth-axes sheet uv\n"
    changed = run(diagonal, True)
    info = json.loads(out.with_suffix(".pfm.json").read_text())
    assert not info["cloth_walk_cache_hit"] and info["cloth_walk_edges"] == 91
    assert changed == run(diagonal, True)
    assert json.loads(out.with_suffix(".pfm.json").read_text())["cloth_walk_cache_hit"]
    # A second budget on a later material should not replace the first.
    pair = dense + ("material other fabric .3 .4 .5 .38\nsurface-detail other felt-walk\n"
                    "object separate\nobj other left.obj\nobj other right.obj\n")
    assert run(pair, False) == run(pair, True)
    both = json.loads(out.with_suffix(".pfm.json").read_text())
    assert both["cloth_walk_cache_hit"] and both["cloth_walk_edges"] == 256
    sizes = sorted(p.stat().st_size for p in cache.glob("*/walk-v1/limits.bin"))
    assert sizes == [9, 9, 10]
    if "dxr" in Path(renderer).stem.lower():
        # Cross both the sparse page and JSON output block boundaries.
        prefix = "material blank diffuse .1 .1 .1\n" + "".join(
            f"quad blank {i} 1 -2 .1 0 0 0 .1 0\n" for i in range(1,4098))
        mixed = sheet.replace("object sheetA", prefix+"object sheetA")
        assert run(mixed, True) == run(mixed.replace("bounds on", "bounds off"), False)
        meta = json.loads(out.with_suffix(".pfm.json").read_text())
        assert meta["primitive_objects"] == [""]*4097 + ["sheetA"]*4
        assert 0 < meta["cloth_slot_bytes"] < meta["primitive_count"]*4
    folded = sheet+"cloth-fold-degrees sheet 65\n"
    assert cold == run(folded, False) == run(folded, True)
    assert cold == run(folded+"cloth-turn-degrees sheet 50\n", True)
    run(folded+"cloth-frame sheet follow\n", True)
    assert cold == run(sheet, True)
    print(renderer, "cloth cache passed")


if __name__ == "__main__":
    for renderer in sys.argv[1:]:
        with tempfile.TemporaryDirectory() as tmp:
            check(renderer, Path(tmp))
