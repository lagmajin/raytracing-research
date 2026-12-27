import argparse
import math
import subprocess
from pathlib import Path


HEADER = "RT_GBUFFER_REFERENCE 3"
MISS = 0xFFFFFFFF
FIELDS = (
    "x y primitive_id edge plane_fallback position_x position_y position_z ray_distance "
    "material_id geometric_nx geometric_ny geometric_nz shading_nx shading_ny shading_nz uv_u uv_v"
)


def read_reference(path):
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != HEADER:
        raise RuntimeError(f"{path}: expected {HEADER}")
    columns = next((line for line in lines if line.startswith("columns ")), None)
    if columns != "columns " + FIELDS:
        raise RuntimeError(f"{path}: unexpected column declaration {columns!r}")
    rows = {}
    for line in lines:
        fields = line.split()
        if len(fields) != 18 or not fields[0].isdigit():
            continue
        x, y = int(fields[0]), int(fields[1])
        rows[(x, y)] = [int(fields[i]) for i in (2, 3, 4, 9)] + [
            float(value) for i, value in enumerate(fields) if i not in (0, 1, 2, 3, 4, 9)
        ]
    return rows


def main():
    parser = argparse.ArgumentParser(description="Compare Vulkan v3 G-buffer attributes with CPU ray references")
    parser.add_argument("--cpu", required=True, type=Path, help="rt_hybrid_primary executable")
    parser.add_argument("--gpu", required=True, type=Path, help="rt_nri_vk_gbuffer_probe executable")
    parser.add_argument("--vert", required=True, type=Path, help="current G-buffer vertex SPIR-V")
    parser.add_argument("--frag", required=True, type=Path, help="current G-buffer fragment SPIR-V")
    parser.add_argument("--scene", type=Path, default=Path("tests/data/hybrid_attribute_triangle.rt"))
    parser.add_argument("--out-dir", type=Path, default=Path("build-nri-probe/attribute-validation"))
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    cpu_path = args.out_dir / "cpu.tsv"
    gpu_path = args.out_dir / "gpu.tsv"

    subprocess.run([str(args.cpu), str(args.scene), "--dump-gbuffer-reference", str(cpu_path)], check=True)
    run = subprocess.run(
        [str(args.gpu), str(args.scene), str(args.vert), str(args.frag), "--position-mode", "ray-plane",
         "--dump-tsv", str(gpu_path)],
        check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    print(run.stdout, end="")
    if "strict_3e-5_value_mismatches=0" not in run.stdout or "value_mismatches=0" not in run.stdout:
        raise RuntimeError("Vulkan probe reported a v3 attribute mismatch")

    cpu, gpu = read_reference(cpu_path), read_reference(gpu_path)
    if cpu.keys() != gpu.keys():
        raise RuntimeError(f"row-domain mismatch: CPU={len(cpu)} GPU={len(gpu)}")
    stable = 0
    max_errors = [0.0] * 12
    for key in cpu:
        c, g = cpu[key], gpu[key]
        if c[:2] != g[:2]:
            raise RuntimeError(f"{key}: edge/plane fallback flags differ: CPU={c[:2]} GPU={g[:2]}")
        if c[0] == MISS or c[1] or c[2]:
            if c[:4] != g[:4] or any(value != 0.0 for value in c[4:]) or any(value != 0.0 for value in g[4:]):
                raise RuntimeError(f"{key}: fallback/miss row is not sentinel plus zero attributes")
            continue
        if c[0] != g[0] or c[3] != g[3]:
            raise RuntimeError(f"{key}: primitive/material mismatch: CPU={c[:4]} GPU={g[:4]}")
        stable += 1
        for i, (a, b) in enumerate(zip(c[4:], g[4:])):
            error = abs(a - b)
            max_errors[i] = max(max_errors[i], error)
            if not math.isfinite(error) or error > 3e-5:
                raise RuntimeError(f"{key}: value field {i} differs by {error:.9g}")
    if stable < 600:
        raise RuntimeError(f"fixture coverage changed unexpectedly: only {stable} stable hits")
    print(f"v3_rows={len(cpu)} stable_hits={stable} max_abs_errors=" + ",".join(f"{e:.9g}" for e in max_errors))


if __name__ == "__main__":
    main()
