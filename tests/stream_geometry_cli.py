"""DXR TLAS changes with a ring of independent upload buffers."""
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

N = 32
SCENE = f"""size {N} {N}
camera 0 1 4.3 0 1 0 0 1 0 32
material red diffuse .65 .08 .06
material wall diffuse .73 .73 .73
material lamp light 12 12 12
quad wall -1 0 1 2 0 0 0 0 -2
obj red smooth.obj
quad lamp -.325 1.98 -.325 .65 0 0 0 0 .65
sphere red 0 1 .3 .14
albedo-map red color.pfm
envmap sky.pfm 1.5
photometry lamp profile.bin
"""
SHIFTS = [0, .0625, .0625, -.0625, 0, .0625, 0, 0, -.0625, .0625]


def expected(shifts, slots, moved):
    stored = [0] * slots
    current = 0
    for frames in [shifts[:6], shifts]:
        changed, written = [], []
        for i, x in enumerate(frames):
            slot = i % slots
            changed.append(int(current != x))
            written.append(moved if current != x and stored[slot] != x else 0)
            if current != x:
                stored[slot] = current = x
    return changed, written


def run(exe, root):
    scene, poses = root / "s.rt", root / "poses.txt"
    scene.write_text(SCENE)
    (root / "smooth.obj").write_text(
        "v -.83 .1 -.7\nv .83 .1 -.7\nv 0 1.47 -.7\n"
        "vn -.45 0 1\nvn .45 0 1\nvn 0 .3 1\nf 1//1 2//2 3//3\n")
    for name, rgb in [("sky", (.2, .3, .4)), ("color", (.1, .9, .5))]:
        (root / (name + ".pfm")).write_bytes(b"PF\n1 1\n-1.0\n" + struct.pack("<3f", *rgb))
    (root / "profile.bin").write_bytes(struct.pack("<8sII", b"RTPHOT1", 360, 91) +
                                       struct.pack("<f", .5) * (360 * 91))
    raw = root / "motion.raw"
    still = root / "frame.pfm"
    common = ["--camera-strata", "--compact-mesh", "--no-stats"]
    grid = ["--sphere-grid", "4", "1", "--spread"]
    seed = 1903

    def draw(out, args, i=0, valid=True):
        cmd = [exe, scene, out, "4", str(seed+i), "5", *common, *args]
        result = subprocess.run(cmd, stdout=subprocess.DEVNULL, capture_output=False,
                                stderr=subprocess.PIPE, text=True)
        assert result.returncode == (0 if valid else 1), (cmd, result.stderr)

    poses.write_text("".join(f"0 {x}\n" for x in SHIFTS))
    original = None
    for policy, slots in [("rebuild", 1), ("allow", 3), ("update", 3), ("update", 1)]:
        draw(raw, [*grid, "--stream", poses, str(slots), "0", "--stream-tlas", policy])
        data = raw.read_bytes()
        assert len(data) == len(SHIFTS) * N*N*16
        if original is None:
            original = data
        assert original == data, (policy, slots)
        meta = json.loads(raw.with_suffix(".raw.json").read_text())
        assert meta["tlas_policy"] == policy and meta["instances"] == 17
        assert meta["moving_instances"] == 4 and meta["stream_scratch_bytes"] > 0
        assert (meta["tlas_changed"], meta["translations_written"]) == expected(SHIFTS, slots, 4)
        assert len(meta["timings"]) == len(SHIFTS)
    for i in (0, 1, 3, 7, 9):
        draw(still, [*grid, "--move-spheres", str(SHIFTS[i])], i)
        frame = data[i*N*N*16:(i+1)*N*N*16]
        flipped = b"".join(frame[j*16:j*16+12] for y in range(N-1, -1, -1)
                           for j in range(y*N, (y+1)*N))
        values = struct.unpack(f"<{3*N*N}f", flipped)
        assert max(values) > 0 and all(map(math.isfinite, values))
        assert flipped == still.read_bytes().split(b"\n", 3)[3], i
    # Same compact geometry and textures with the alternative sphere solver.
    draw(raw, [*grid, "--stream", poses, "3", "0", "--sphere-projection", "--stream-tlas", "update"])
    projected = raw.read_bytes()
    assert json.loads(raw.with_suffix(".raw.json").read_text())["sphere_projection"]
    draw(raw, [*grid, "--stream", poses, "1", "0", "--sphere-projection"])
    assert raw.read_bytes() == projected
    poses.write_text("0 0\n0.01 0\n0 0\n")
    draw(raw, ["--stream", poses, "3", "0", "--stream-tlas", "update"])
    meta = json.loads(raw.with_suffix(".raw.json").read_text())
    assert meta["tlas_changed"] == [0, 0, 0]
    assert meta["descriptor_bytes"] == meta["stream_scratch_bytes"] == 0
    draw(raw, ["--stream-tlas", "update"], valid=False)
    draw(raw, [*grid, "--stream", poses, "3", "1"], valid=False)


def numerical_regression(exe, root):
    # Previously different single-frame images on RTX 4070 Ti. One case
    # stresses tiny spheres, the other almost coincident translated instances.
    room = (Path(__file__).resolve().parents[1]/"scenes"/"cornell.rt").read_text(encoding="utf-8")
    room = "\n".join(line for line in room.splitlines() if not line.startswith("sphere "))
    room = room.replace("size 64 64", "size 96 96")
    scene, poses, raw = root/"grid.rt", root/"grid.txt", root/"grid.raw"
    for n, offset, seed, spread in [(256, .0175989743, 34319+44, False),
                                    (128, .040997042, 34117+45, True)]:
        scene.write_text(room + f"\nsphere blue 0 1 0 {.64/n}\n", encoding="utf-8")
        # Force a different transform at the end of warm-up.
        poses.write_text(f"0 {offset}\n0 0\n")
        args = [exe, scene, raw, "4", str(seed), "5", "--no-stats", "--camera-strata",
                "--sphere-grid", str(n), "1", "--sphere-projection", "--stream", poses, "1", "0"]
        if spread:
            args.append("--spread")
        frames = []
        for policy in ("rebuild", "update"):
            subprocess.run([*args, "--stream-tlas", policy], check=True, stdout=subprocess.DEVNULL)
            frames.append(raw.read_bytes())
        assert len(frames[0]) == 2*96*96*16 and frames[0] == frames[1]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        run(Path(sys.argv[1]).resolve(), Path(temp))
        numerical_regression(Path(sys.argv[1]).resolve(), Path(temp))
