"""Generate a deterministic sphere grid to stress BVH traversal."""
import argparse
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("output")
p.add_argument("--side", type=int, default=20)
args = p.parse_args()
if args.side < 1 or args.side > 200:
    p.error("side must be between 1 and 200")
n = args.side
extent = n * 0.6
lines = [
    "size 64 64",
    f"camera 0 {extent*0.85} {extent*1.65}  0 0 0  0 1 0  42",
    "material floor diffuse 0.6 0.6 0.6",
    "material red diffuse 0.65 0.12 0.08",
    "material blue diffuse 0.1 0.25 0.65",
    "material lamp light 18 18 18",
    f"quad floor {-extent} 0 {extent}  {2*extent} 0 0  0 0 {-2*extent}",
    f"quad lamp {-extent/2} {extent} {-extent/2}  {extent} 0 0  0 0 {extent}",
]
for y in range(n):
    for x in range(n):
        px, pz = (x-(n-1)/2)*0.6, (y-(n-1)/2)*0.6
        mat = "red" if (x+y) % 2 else "blue"
        lines.append(f"sphere {mat} {px:.6g} 0.22 {pz:.6g} 0.22")
path = Path(args.output)
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text("\n".join(lines)+"\n", encoding="utf-8")
