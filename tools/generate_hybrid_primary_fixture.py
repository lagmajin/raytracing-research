#!/usr/bin/env python3
"""Generate a deterministic opaque layered-overdraw scene for CPU/Vulkan/DXR probes."""
from __future__ import annotations

import argparse
from pathlib import Path


def make_scene(width: int, height: int, layers: int, spacing: float) -> str:
    top = (layers - 1) * spacing
    blocker_z = top + max(0.6, layers * spacing * 0.75)
    light_z = blocker_z + 1.2
    lines = [
        f"size {width} {height}",
        "camera 0 0 5  0 0 0  0 1 0  45",
        "material receiver diffuse 0.72 0.68 0.60",
        "material blocker diffuse 0.25 0.30 0.35",
        "material lamp light 12 12 12",
    ]
    for layer in range(layers):
        z = layer * spacing
        lines.append(f"quad receiver -4 -4 {z:.9g}  8 0 0  0 8 0")
    lines.append(f"quad blocker -0.4 0 {blocker_z:.9g}  0.8 0 0  0 0.8 0")
    # Cross(u,v) points toward the receiver, so the quad emits along -Z.
    lines.append(f"quad lamp -0.4 1.2 {light_z:.9g}  0.8 0 0  0 -0.8 0")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--size", nargs=2, type=int, metavar=("WIDTH", "HEIGHT"), default=(64, 64))
    parser.add_argument("--layers", type=int, default=64)
    parser.add_argument("--spacing", type=float, default=0.01)
    args = parser.parse_args()
    width, height = args.size
    if width < 1 or height < 1 or args.layers < 1 or args.layers > 4096 or not (args.spacing > 0):
        parser.error("size and layer count must be positive; layers may not exceed 4096; spacing must be positive")
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(make_scene(width, height, args.layers, args.spacing), encoding="utf-8")
    print(f"scene={output} size={width}x{height} layers={args.layers} triangles={2 * (args.layers + 2)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
