"""End-to-end translated BVH comparisons against independent still renders."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

SCENE = """size 24 24
camera 0 1 4.3 0 1 0 0 1 0 32
material red diffuse .65 .08 .06
material wall diffuse .73 .73 .73
material lamp light 12 12 12
quad wall -1 0 1 2 0 0 0 0 -2
quad wall -1 0 -1 2 0 0 0 2 0
quad lamp {x} 1.98 -.325 .65 0 0 0 0 .65
quad lamp -.35 1.96 -.9 .4 0 0 0 0 .3
sphere red {a} .3 .25 .3
sphere wall {b} .25 0 .25
box red {c} .2 -.5 .28 .4 .28
"""
OPTS = ["--camera-strata", "--light-sampling", "tree", "--cache-light-geometry", "--workers", "2"]
MOTION = """# original frame
hold
2 1 .125 0 0   4 2 .25 0 0    6 12 -.25 0 0
4 1 .25 0 0  # unchanged
4 1 -.125 0 0    6 12 0 0 0
hold
2 1 0 0 0 4 2 0 0 0
"""


def run(exe, d):
    path = d / "scene.rt"
    edits = d / "edits.txt"
    edits.write_text(MOTION)

    def draw(output, *args, ok=True):
        r = subprocess.run([exe, path, output, "4", "3691", "5", *OPTS, *args],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert (r.returncode == 0) == ok, (args, r.stderr)

    base = (-.375, -.5, .25, 0.)
    second = (-.25, -.25, .5, -.25)
    third = (-.25, -.625, .5, 0.)
    refs = []
    for x, a, b, c in [base, second, second, third, third, base]:
        path.write_text(SCENE.format(x=x, a=a, b=b, c=c))
        draw(d/"still.pfm", "--brute")
        refs.append((d/"still.pfm").read_bytes())
    assert refs[0] != refs[1] != refs[3]
    options = ["--single8", "--sah-sparse", "--stream-pack", "--interval8", "--guard-faces"]
    for mode in ("full", "refit", "auto", "rebuild"):
        prefix = d/"frames"/mode
        draw(prefix, *options, "--motion", edits, mode)
        report = json.loads(prefix.with_suffix(".json").read_text())
        assert report["policy"] == mode
        frames = report["frames"]
        assert [f["changed"] for f in frames] == [0, 15, 0, 13, 0, 3]
        assert report["original_bytes"] >= 15 * 24
        for i, frame in enumerate(frames):
            assert (prefix.parent / f"{mode}.{i:04d}.pfm").read_bytes() == refs[i], (mode, i)
            assert frame["primary"] == 24 * 24 * 4
            if not frame["changed"]:
                assert not frame["rebuilt"] and frame["visited"] == 0
            elif mode == "refit":
                assert frame["primitive_bounds"] == frame["changed"]
            elif mode == "full":
                assert frame["primitive_bounds"] == 18
            elif mode == "rebuild":
                assert frame["rebuilt"]
    # A moved light changes the integrand even on rays that never test its geometry.
    for mode in ("sweep", "reuse"):
        draw(d/"bad", *options, "--motion", edits, mode, ok=False)
    edits.write_text("# camera and lights now fixed\nhold\n4 1 .125 0 0\n4 1 .125 0 0\n4 1 -.125 0 0\n4 1 0 0 0\n")
    flags = ["--single8", "--interval8", "--cache-camera-frame", "--tile", "16"]
    for mode in ("sweep", "reuse"):
        prefix = d/mode
        draw(prefix, *flags, "--motion", edits, mode)
        frames = json.loads(prefix.with_suffix(".json").read_text())["frames"]
        for i in range(len(frames)):
            f = frames[i]
            assert f["primary"] + f["reused_pixels"]*4 == 24*24*4
            if mode == "reuse":
                assert (d/f"reuse.{i:04d}.pfm").read_bytes() == (d/f"sweep.{i:04d}.pfm").read_bytes()
                if i == 2:
                    assert f["primary"] == f["bounce"] == f["shadow"] == 0
                elif i:
                    assert 0 < f["reused_pixels"] < 24*24
            else:
                assert f["reused_pixels"] == 0
        assert (d/f"{mode}.0004.pfm").read_bytes() == refs[0]
    for args in ([], ["--camera-pair"], ["--camera-sobol", "--path-sobol", "--path-sobol-packet"],
                 ["--motion-reseed"]):
        for mode in ("sweep", "reuse", "samples", "bounded"):
            draw(d/mode, *flags, "--motion", edits, mode, *args)
            frames = json.loads((d/(mode+".json")).read_text())["frames"]
            for i, f in enumerate(frames):
                assert f["primary"] + f["reused_samples"] == 24*24*4
                if "--motion-reseed" in args:
                    assert f["reused_samples"] == 0
                if mode != "sweep":
                    assert (d/f"{mode}.{i:04d}.pfm").read_bytes() == (d/f"sweep.{i:04d}.pfm").read_bytes()
            if mode == "samples" and "--motion-reseed" not in args:
                assert frames[1]["reused_samples"] > 4*frames[1]["reused_pixels"]
    # Moving both room quads exhausts the mixed-pixel budget.
    edits.write_text("hold\n0 2 .15 0 0\n0 2 0 0 0\n")
    for mode in ("sweep", "bounded"):
        draw(d/mode, *flags, "--motion", edits, mode)
    assert json.loads((d/"bounded.json").read_text())["bypassed_pixels"] > 0
    for i in range(3):
        assert (d/f"bounded.{i:04d}.pfm").read_bytes() == (d/f"sweep.{i:04d}.pfm").read_bytes()
    draw(d/"bad", *flags, "--motion", edits, "bounded", "--shadow-roulette", ".2", ok=False)
    draw(d/"bad", *flags, "--motion", edits, "samples", "--shadow-roulette", ".2", ok=False)
    draw(d/"bad", "--motion", edits, "refit", ok=False)
    draw(d/"bad", *options, "--motion", edits, "unknown", ok=False)
    for bad in ("", "# empty", "hold 1", "0 0 0 0 0", "0 1 nan 0 0", "18 1 0 0 0", "-1 2 1 0 0",
                "1 2 0 0", "1 2 0 0 0 junk", "1 2 0 0 0 2 3 0 0 0", "2 1 0 0 0 1 1 0 0 0"):
        edits.write_text(bad)
        draw(d/"bad", *options, "--motion", edits, "refit", ok=False)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        run(Path(sys.argv[1]).resolve(), Path(temp))
