"""End-to-end, offline spectral smoke test. No third-party Python packages."""
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOM = """size 16 16
camera 0 1 4.3 0 1 0 0 1 0 32
material red diffuse .8 .25 .1
material teal diffuse .1 .9 .8
material wall diffuse .75 .75 .75
material bulb light 4 4 4
quad wall -1 0 1 2 0 0 0 0 -2
quad red -1 0 -1 2 0 0 0 2 0
quad teal -1 0 1 0 0 -2 0 2 0
quad teal 1 0 -1 0 0 2 0 2 0
quad wall -1 2 -1 2 0 0 0 0 2
quad bulb -.5 1.98 -.5 1 0 0 0 0 1
"""
# Disjoint sensitivities give one wavelength per channel. The standard RGB
# integrator becomes a per-pixel oracle even after repeated colored bounces.
A = """nm X Y Z red teal
420 0 0 1 .1 .8
555 0 1 0 .25 .9
640 1 0 0 .8 .1
"""
B = """nm X Y Z red teal
430 0 .2 1 .3 .1
600 .5 .4 0 .6 .9
"""


def read(path):
    with path.open("rb") as file:
        assert file.readline().strip() == b"PF"
        assert file.readline().split() == [b"16", b"16"]
        scale = float(file.readline())
        assert abs(scale) == 1.
        data = struct.unpack(("<" if scale < 0 else ">") + "768f", file.read())
    assert all(math.isfinite(x) for x in data)
    return data


def check(exe, root):
    scene = root / "scene.rt"
    scene.write_text(ROOM, encoding="ascii")
    for name, data in (("a", A), ("b", B), ("bad", A.replace("red teal", "teal red"))):
        (root / name).write_text(data, encoding="ascii")

    def render(label, depth, *options, invalid=False):
        path = root / f"{label}.pfm"
        command = [exe, scene, path, "32", "503", str(depth), *options]
        run = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=90)
        if invalid:
            assert run.returncode != 0 and not path.exists(), command
            return None
        if run.returncode != 0:
            raise RuntimeError(f"{command}: {run.stderr}")
        return path

    rgb = read(render("rgb", 6))
    a = read(render("a", 6, "--spectral-table", "a", "--resident", "2"))
    b = read(render("b", 6, "--spectral-table", "b"))
    pair = render("pair", 6, "--spectral-pair", "a", "b", "--resident", "2")
    stats = json.loads(Path(str(pair) + ".json").read_text(encoding="utf-8"))
    assert stats["spectral_samples"] == 3 and stats["spectral_pair_samples"] == 2
    assert stats["spectral_states"] == 21 and stats["spectral_transitions"] == 30
    assert stats["color_space"] == "XYZ" and len(stats["resident_ms"]) == 2
    assert max(a) > 1 and max(abs(x-y) for x, y in zip(a, b)) > .1
    for expected, actual in ((rgb, a), (a, read(pair)), (b, read(Path(str(pair)+".second.pfm")))):
        worst = max(abs(x-y) for x, y in zip(expected, actual))
        assert worst < 4.e-6, worst

    # Under a disjoint spectrum A can terminate at black early, while B
    # needs later bounces. Isolate the next sample from this RNG consumption.
    (root/"black").write_text("nm X Y Z red teal\n555 1 1 1 0 .8\n", encoding="ascii")
    dark = render("dark", 6, "--camera-iid", "--spectral-table", "black")
    lit = render("lit", 6, "--camera-iid", "--spectral-table", "b")
    both = render("both", 6, "--camera-iid", "--spectral-pair", "black", "b")
    for single, other in ((dark, both), (lit, Path(str(both)+".second.pfm"))):
        assert max(abs(a-b) for a, b in zip(read(single), read(other))) < 4.e-6

    # Different geometric scattering laws with the same spectral tint.
    scene.write_text(ROOM + """material gloss ggx:v .8 .25 .1 .26
material crystal glass .1 .9 .8 1.5
material silver mirror .8 .25 .1
sphere gloss -.6 .32 .1 .31
sphere crystal 0 .32 .1 .29
sphere silver .6 .32 .1 .29
""", encoding="ascii")
    with (root/"objects").open("w", encoding="ascii") as file:
        file.write("nm X Y Z red teal gloss crystal silver\n")
        for line in A.splitlines()[1:]:
            _, _, _, _, red, teal = line.split()
            file.write(f"{line} {red} {teal} {red}\n")
    oracle = read(render("surface-rgb", 6))
    glossy = render("surface-xyz", 6, "--spectral-table", "objects")
    assert max(abs(x-y) for x, y in zip(read(glossy), oracle)) < 4.e-6
    assert max(abs(x-y) for x, y in zip(rgb, oracle)) > .05
    assert json.loads(Path(str(glossy)+".json").read_text())["spectral_states"] == 21

    # Compare common sample prefixes against rendering each depth from scratch.
    options = ("--spectral-table", "objects", "--camera-iid")
    combined = render("depths", 8, *options, "--spectral-depths", "1,2,4,6", "--resident", "2")
    stats = json.loads(Path(str(combined)+".json").read_text())
    assert stats["spectral_depths"] == [1, 2, 4, 6]
    prev = [0.] * 768
    for depth in [1, 2, 4, 6, 8]:
        standalone = read(render(f"depth{depth}", depth, *options))
        actual = read(combined if depth == 8 else Path(str(combined)+f".d{depth}.pfm"))
        error = max(abs(a-b) for a, b in zip(standalone, actual))
        assert error < 4.e-6, (depth, error)
        assert all(b+1.e-6 >= a for a, b in zip(prev, actual))
        prev = actual
    assert max(prev) > .1
    tails = render("tails", 8, *options, "--spectral-tails", "1,2,4,6")
    assert json.loads(Path(str(tails)+".json").read_text())["spectral_tails"] == [1, 2, 4, 6]
    total = read(tails)
    for depth in [1, 2, 4, 6]:
        small = read(Path(str(tails)+f".tail{depth}.pfm"))
        prefix = read(Path(str(combined)+f".d{depth}.pfm"))
        assert min(small) >= 0 and max(small) > 0
        assert max(abs(x-y-z) for x, y, z in zip(total, prefix, small)) < 4.e-6

    # No diffuse events at depth one. Test the root response on a visible emitter.
    scene.write_text(ROOM.replace("0 1 4.3 0 1 0 0 1 0", "0 1 0 0 2 0 0 0 -1"), encoding="ascii")
    lamp = render("lamp", 1, "--spectral-pair", "a", "b")
    assert all(abs(x-4) < 1.e-6 for x in read(lamp))
    for i, value in enumerate(read(Path(str(lamp)+".second.pfm"))):
        assert abs(value - (2., 2.4, 4.)[i % 3]) < 4.e-6
    cut = render("singlecut", 4, "--spectral-table", "a", "--spectral-depths", "1")
    assert read(Path(str(cut)+".d1.pfm")) == read(lamp)
    empty = render("zero_tail", 6, "--spectral-table", "a", "--spectral-tails", "1")
    assert not any(read(Path(str(empty)+".tail1.pfm")))
    render("mixed", 6, "--spectral-table", "a", "--spectral-tails", "1", "--spectral-depths", "2",
           invalid=True)
    for bad in ["0", "6", "1,1", "3,2", "1,", "1,2,3,4,5", "bad", "3p"]:
        render("cuts_error", 6, "--spectral-table", "a", "--spectral-depths", bad, invalid=True)
    for incompatible in [(), ("--spectral-pair", "a", "b"), ("--spectral-table", "a", "--terminal-nee"),
                         ("--spectral-table", "b", "--prefix-depth", "2")]:
        render("cuts_mode", 6, "--spectral-depths", "2", *incompatible, invalid=True)
    render("two_modes", 6, "--spectral-pair", "a", "b", "--spectral-table", "a", invalid=True)
    render("roulette", 6, "--spectral-pair", "a", "b", "--rr-depth", "2", invalid=True)
    render("mismatch", 6, "--spectral-pair", "a", "bad", invalid=True)
    render("overflow", 65, "--spectral-table", "a", invalid=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        check(Path(sys.argv[1]).resolve(), Path(directory))
