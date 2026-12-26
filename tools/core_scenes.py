"""Deterministic geometry workloads shared by the CPU and DXR probes."""
from pathlib import Path
import math
import random


def _terrain(n):
    def point(i, j):
        x, z = 1.9 * i / n - .95, .95 - 1.9 * j / n
        y = .19 + .093 * math.sin(7 * x) * math.cos(9 * z) + .036 * math.sin(17 * z + 8 * x)
        return x, y, z

    def triangle(p, q, r):
        values = (*p, *(b - a for a, b in zip(p, q)), *(b - a for a, b in zip(p, r)))
        return "triangle blue " + " ".join(f"{v:.15g}" for v in values) + "\n"

    for i in range(n):
        for j in range(n):
            a, b, c, d = (point(i + u, j + v) for u, v in ((0, 0), (1, 0), (0, 1), (1, 1)))
            yield triangle(a, b, c)
            yield triangle(d, c, b)


def geometry(name, width=64):
    room = Path("scenes/cornell.rt").read_text(encoding="utf-8").replace("size 64 64", f"size {width} {width}")
    if name == "room":
        return room
    empty = "\n".join(line for line in room.splitlines() if not line.startswith("sphere ")) + "\n"
    if name == "grid":
        return empty + "".join(f"sphere blue {-.928+i*.064:.6f} .03 {-.928+j*.064:.6f} .03\n"
                               for i in range(30) for j in range(30))
    if name == "layers":
        return empty + "".join(f"sphere blue {(x-4)*.21:.6f} {.15+y*.21:.6f} {-.88+.16*z:.6f} .077\n"
                               for z in range(12) for x in range(9) for y in range(7))
    if name == "scatter":
        # Independent jitter on a coarser grid, with a gap between spheres.
        rng = random.Random(31337)
        lines = []
        for i in range(10):
            for j in range(9):
                for k in range(10):
                    if rng.random() < .4:
                        continue
                    x, y, z = ((t + rng.uniform(.3, .7)) * .2 for t in (i, j, k))
                    radius = rng.uniform(.018, .054)
                    mat = rng.choice(("blue", "white", "red"))
                    lines.append(f"sphere {mat} {x-1:.8f} {y:.8f} {z-1:.8f} {radius:.8f}\n")
        return empty + "".join(lines)
    if name in ("terrain", "mesh", "large"):
        return empty + "".join(_terrain({"terrain": 28, "mesh": 96, "large": 224}[name]))
    if name == "mixed":
        # Interleave shape types to catch algorithms assuming an input order.
        tri = list(_terrain(24))
        tri.insert(0, "sphere white -.45 .75 -.25 .32\n")
        tri.insert(51, "sphere blue .43 .68 .32 .30\n")
        return "\n".join(empty.splitlines()[:8] + tri[:11] + empty.splitlines()[8:11] +
                         tri[11:97] + empty.splitlines()[11:] + tri[97:]) + "\n"
    raise ValueError(f"unknown workload {name!r}")


def write_scene(root, name, width=64):
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{name}.rt"
    path.write_text(geometry(name, width), encoding="utf-8", newline="\n")
    return path
