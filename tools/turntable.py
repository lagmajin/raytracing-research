"""Render a .rt scene sequence while orbiting its camera around the look-at point."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import tempfile


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def add(a, b):
    return tuple(x+y for x, y in zip(a, b))


def mul(a, s):
    return tuple(x*s for x in a)


def rotate(v, axis, angle):
    c, s = math.cos(angle), math.sin(angle)
    cross = (axis[1]*v[2]-axis[2]*v[1], axis[2]*v[0]-axis[0]*v[2],
             axis[0]*v[1]-axis[1]*v[0])
    return add(add(mul(v, c), mul(cross, s)), mul(axis, dot(axis, v)*(1-c)))


def parse_scene(text):
    lines = text.splitlines()
    for index, line in enumerate(lines):
        body, sep, comment = line.partition("#")
        fields = body.split()
        if fields and fields[0] == "camera":
            if any(other.partition("#")[0].split()[:1] == ["camera"] for other in lines[index+1:]):
                raise ValueError("expected one camera line")
            if len(fields) != 11:
                raise ValueError("camera line must have eye, target, up, and horizontal FOV")
            values = tuple(float(value) for value in fields[1:])
            if not all(math.isfinite(value) for value in values):
                raise ValueError("camera values must be finite")
            eye, target, up = values[:3], values[3:6], values[6:9]
            fov = values[9]
            distance = math.sqrt(sum((a-b)**2 for a, b in zip(eye, target)))
            up_length = math.sqrt(dot(up, up))
            if distance == 0 or up_length == 0 or fov <= 0 or fov >= 179:
                raise ValueError("camera eye, up, or FOV is invalid")
            lines[index] = None
            return lines, index, comment if sep else "", eye, target, mul(up, 1/up_length), fov
    raise ValueError("scene has no camera line")


def scene_for_frame(lines, camera_index, comment, eye, target, up, fov):
    output_lines = list(lines)
    output_lines[camera_index] = "camera " + " ".join(f"{x:.17g}" for x in (*eye, *target, *up, fov))
    if comment:
        output_lines[camera_index] += " #" + comment
    return "\n".join(line for line in output_lines if line is not None) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path, help="input .rt scene")
    parser.add_argument("--exe", required=True, type=Path, help="rt_render or rt_dxr executable")
    parser.add_argument("--out-dir", required=True, type=Path, help="directory for PFM/JSON frames")
    parser.add_argument("--frames", type=int, default=36, help="number of frames")
    parser.add_argument("--start-deg", type=float, default=0.0, help="starting orbit angle in degrees")
    parser.add_argument("--sweep-deg", type=float, default=360.0,
                        help="orbit amount; full turns omit the duplicate endpoint")
    parser.add_argument("--spp", type=int, default=16)
    parser.add_argument("--seed", type=int, default=1000, help="first frame seed; later frames increment it")
    parser.add_argument("--depth", type=int, default=6)
    args = parser.parse_args(argv)
    if args.seed < 0 or args.seed + args.frames > 2**32:
        parser.error("frame seeds must fit unsigned 32-bit integers")
    if args.frames < 1 or args.spp < 1 or args.depth < 1:
        parser.error("frames, spp, and depth must be positive")
    if (not math.isfinite(args.start_deg) or not math.isfinite(args.sweep_deg) or
            args.sweep_deg == 0 or abs(args.sweep_deg) > 360):
        parser.error("orbit angles must be finite and sweep must be between -360 and 360 degrees")
    scene_path = args.scene.resolve()
    exe_path = args.exe.resolve()
    out_dir = args.out_dir.resolve()
    try:
        source = scene_path.read_text(encoding="utf-8-sig")
        lines, camera_index, comment, eye, target, up, fov = parse_scene(source)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if not exe_path.is_file():
        parser.error(f"renderer executable not found: {exe_path}")
    paths = [(out_dir / f"frame_{i:04d}.pfm", out_dir / f"frame_{i:04d}.camera.json")
             for i in range(args.frames)]
    sidecars = [Path(str(pfm) + ".json") for pfm, _ in paths]
    if any(p.exists() for pair in paths for p in pair) or any(p.exists() for p in sidecars):
        parser.error("one or more output files already exist; choose a new --out-dir")
    if scene_path in {p.resolve() for pair in paths for p in pair}:
        parser.error("output must not overwrite the input scene")
    out_dir.mkdir(parents=True, exist_ok=True)
    axis = up
    staged = tempfile.NamedTemporaryFile(prefix=".turntable-", suffix=".rt",
                                        dir=scene_path.parent, delete=False)
    frame_scene = Path(staged.name)
    staged.close()
    try:
        for index, (pfm_path, json_path) in enumerate(paths):
            degrees = args.start_deg + args.sweep_deg * index / args.frames
            offset = rotate(tuple(a-b for a, b in zip(eye, target)), axis, math.radians(degrees))
            position = add(target, offset)
            text = scene_for_frame(lines, camera_index, comment, position, target, up, fov)
            frame_scene.write_text(text, encoding="utf-8")
            command = [str(exe_path), str(frame_scene), str(pfm_path), str(args.spp),
                       str(args.seed + index), str(args.depth)]
            subprocess.run(command, check=True)
            metadata = {"frame": index, "frames": args.frames, "angle_deg": degrees,
                        "eye": list(position), "target": list(target), "up": list(up),
                        "fov_deg": fov, "spp": args.spp, "seed": args.seed + index,
                        "depth": args.depth, "image": pfm_path.name}
            json_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    finally:
        frame_scene.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
