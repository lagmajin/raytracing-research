#!/usr/bin/env python3
"""Compare the direct-shadow endpoint probe with a distinct near-light blocker."""
import argparse
import pathlib
import subprocess
import tempfile


def run(exe: pathlib.Path, scene: pathlib.Path, work: pathlib.Path, tag: str, mode: str):
    pfm = work / f"{tag}-{mode}.pfm"
    tsv = work / f"{tag}-{mode}.tsv"
    command = [str(exe), str(scene), "--dump-direct", str(pfm), str(tsv)]
    if mode != "original":
        command += ["--shadow-segment", mode]
    subprocess.run(command, check=True, capture_output=True, text=True)
    rows = {}
    for line in tsv.read_text(encoding="ascii").splitlines():
        fields = line.split()
        if len(fields) == 7 and fields[0].isdigit():
            x, y, light, visible, blocker, distance, source = fields
            rows[(int(x), int(y))] = (int(light), int(visible), int(blocker), float(distance), int(source))
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("rt_hybrid_primary", type=pathlib.Path)
    parser.add_argument("layered_scene", type=pathlib.Path,
                        help="64x64 stacked receiver fixture with blocker and area light")
    args = parser.parse_args()
    exe = args.rt_hybrid_primary.resolve()
    source = args.layered_scene.resolve().read_text(encoding="ascii")
    old_blocker = "quad blocker -0.4 0 1.23  0.8 0 0  0 0.8 0"
    near_blocker = "quad blocker -0.12 0.68 2.42999  0.24 0 0  0 0.24 0"
    if source.count(old_blocker) != 1:
        raise SystemExit("fixture must contain the expected single blocker quad")
    with tempfile.TemporaryDirectory(prefix="cpu-shadow-segment-") as temp:
        work = pathlib.Path(temp)
        base_scene = work / "base.rt"
        near_scene = work / "near.rt"
        base_scene.write_text(source, encoding="ascii")
        near_scene.write_text(source.replace(old_blocker, near_blocker), encoding="ascii")

        base_old = run(exe, base_scene, work, "base", "original")
        base_new = run(exe, base_scene, work, "base", "offset-origin")
        for pixel in ((0, 63), (63, 63)):
            old = base_old[pixel]
            new = base_new[pixel]
            assert old[1] == 0 and old[2] == 65, (pixel, old)
            assert new[1] == 1 and new[2] == 0xFFFFFFFF, (pixel, new)

        near_old = run(exe, near_scene, work, "near", "original")
        near_new = run(exe, near_scene, work, "near", "offset-origin")
        old, new = near_old[(32, 32)], near_new[(32, 32)]
        assert old[1] == 0 and old[2] == 64, old
        assert new[1] == 0 and new[2] == 64, new
        print("endpoint self-hit: two corner pixels become visible with offset-origin")
        print(f"near distinct blocker: original id={old[2]} t={old[3]:.12g}; "
              f"offset-origin id={new[2]} t={new[3]:.12g}; remains blocked")


if __name__ == "__main__":
    main()
