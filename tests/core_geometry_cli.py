"""Small self-contained integration checks for CPU and DXR geometry modes."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

SCENE = """size 32 32
camera 0 1 4.3 0 1 0 0 1 0 32
material red diffuse .65 .08 .06
material teal diffuse .12 .63 .36
material wall diffuse .73 .73 .73
material bulb light 12 12 12
triangle red -.85 .22 .4 1 0 0 .01 1.36 .1
quad wall -1 0 1 2 0 0 0 0 -2
quad red -1 0 -1 2 0 0 0 2 0
triangle teal .21 .23 .73 .61 0 0 .4 .76 -.1
quad teal -1 0 1 0 0 -2 0 2 0
sphere wall .37 .42 -.45 .37
quad wall 1 0 -1 0 0 2 0 2 0
quad wall -1 2 -1 2 0 0 0 0 2
quad bulb -.325 1.98 -.325 .65 0 0 0 0 .65
triangle teal -.2 .1 -.57 .6 .3 .02 -.01 .4 .1
"""
MAPS = """albedo-map red color.pfm
uv-transform red 2 3 .15 .35
normal-map normal.pfm
envmap env.pfm 1.5
"""
PROFILE = "photometry bulb profile.bin\n"


def pixels(raw):
    header, size, scale, values = raw.split(b"\n", 3)
    assert (header, size, float(scale)) == (b"PF", b"32 32", -1.)
    return struct.unpack("<3072f", values)


def exercise(exe, root, gpu):
    scene, frame = root / "case.rt", root / "image.pfm"

    def draw(extra, flags):
        scene.write_text(SCENE + extra, encoding="utf-8")
        subprocess.run([exe, scene, frame, "4", "113", "5", "--camera-strata", "--resident", "2",
                        *flags.split()], check=True, stdout=subprocess.DEVNULL)
        data = json.loads(frame.with_suffix(".pfm.json").read_text())
        return frame.read_bytes(), data

    with (root / "profile.bin").open("wb") as f:
        f.write(struct.pack("<8sII", b"RTPHOT1", 360, 91))
        f.write(struct.pack("<f", .5) * (360 * 91))
    for name, color in (("normal", [.5, .5, 1.] * 4), ("env", [.2, .3, .5] * 4),
                        ("alpha", [0., 0., 0., 1., 1., 1.] * 2),
                        ("color", [1., .3, .3, .3, 1., .3, .3, .3, 1., .4, .6, .8])):
        (root / (name + ".pfm")).write_bytes(b"PF\n2 2\n-1.0\n" + struct.pack("<12f", *color))
    base, meta = draw("", "")
    assert max(pixels(base)) > 0
    half, _ = draw(PROFILE, "")
    assert all(a * .5 == b for a, b in zip(pixels(base), pixels(half)))
    if gpu:
        assert meta["face_records"] == 9 and meta["input_triangles"] == 18
        variants = ["--compact-faces", "--compact-faces --index-vertices", "--compact-mesh", "--trace-mesh --object-runs"]
    else:
        variants = ["--brute", "--sah --binary-near --reciprocal --defer-hit", "--single8",
                    "--single8 --guard-faces --interval8 --sah-sparse --stream-pack",
                    "--sah --leaf-size 8 --sah-sweep 64 "
                    "--bvh8 --compact8 --near-auto --mask-children --sah-pack 1 --defer-hit"]
    for flags in variants:
        image, info = draw("", flags)
        assert image == base, flags
        if gpu:
            assert info["input_triangles"] == 15
            assert info["vertex_bytes"] + info["index_bytes"] < meta["vertex_bytes"] or "--index-vertices" in flags
            if "--trace-mesh" in flags:
                assert info["trace_mesh"] and info["triangle_blas_policy"] == "trace"
                assert [name for count, name in info["primitive_object_runs"]
                        for _ in range(count)] == meta["primitive_objects"]
            if flags == "--compact-mesh":
                assert info["blas_policy"] == "trace" and info["triangle_blas_policy"] == "memory"
        elif "--guard-faces" in flags:
            assert info["face_outside"] and info["face_inside"]
            assert info["sah_sparse"] and info["stream_pack"] and info["pack_transitions"] > 0
            if info["avx2"]:
                assert info["interval_masks"] and info["single_queries"]

    for extra in (MAPS + PROFILE, "opacity-map alpha.pfm\n"):
        original, _ = draw(extra, "")
        assert original != base, extra
        packed, stats = draw(extra, "--compact-mesh" if gpu else "--single8 --interval8 --guard-faces")
        assert original == packed, extra
        if not gpu and extra.startswith("opacity-map"):
            assert not stats["deferred_hits"]
    if not gpu:
        for flags in ("--leaf-size 9", "--sah-stop nan", "--single8 --leaf-size 4",
                      "--interval8 --bvh8", "--sah-pack 1", "--binary-near --avx2",
                      "--stream-pack", "--avx2 --sah-pack 0 --stream-pack"):
            result = subprocess.run([exe, scene, frame, "1", "5", "5", *flags.split()],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            assert result.returncode == 1 and result.stderr, flags


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(sys.argv[1]).resolve(), Path(folder), "--dxr" in sys.argv)
