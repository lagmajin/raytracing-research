#!/usr/bin/env python3
"""Compare Vulkan hybrid direct shading with CPU smooth-normal/linear-albedo reference."""
from __future__ import annotations

import argparse
import shutil
import tempfile
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm  # noqa: E402


def run(command: list[str], expect_success: bool = True) -> str:
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    if expect_success and result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(command)}\n{result.stdout}\n{result.stderr}")
    if not expect_success and result.returncode == 0:
        raise RuntimeError(f"command unexpectedly succeeded: {' '.join(command)}")
    return result.stdout + result.stderr


def visibility(path: Path) -> dict[tuple[int, int, int], tuple[int, int, float, int]]:
    records = {}
    for line in path.read_text(encoding="ascii").splitlines():
        fields = line.split()
        if fields and fields[0].isdigit():
            if len(fields) != 7:
                raise RuntimeError(f"unexpected visibility row in {path}: {line}")
            key = tuple(map(int, fields[:3]))
            records[key] = (int(fields[3]), int(fields[4]), float(fields[5]), int(fields[6]))
    return records


def compare(cpu_tsv: Path, gpu_tsv: Path, tolerance: float) -> tuple[int, float]:
    cpu, gpu = visibility(cpu_tsv), visibility(gpu_tsv)
    if cpu.keys() != gpu.keys():
        raise RuntimeError(f"visibility key mismatch: CPU={len(cpu)} GPU={len(gpu)}")
    blocker_t_error = 0.0
    for key, expected in cpu.items():
        actual = gpu[key]
        if expected[:2] != actual[:2] or expected[3] != actual[3]:
            raise RuntimeError(f"visibility/blocker/source mismatch at {key}: CPU={expected} GPU={actual}")
        blocker_t_error = max(blocker_t_error, abs(expected[2] - actual[2]))
    if blocker_t_error > tolerance:
        raise RuntimeError(f"blocker t error {blocker_t_error:.9g} exceeds {tolerance:.9g}")
    return len(cpu), blocker_t_error


def cpu_direct(cpu: Path, scene: Path, output: Path, stem: str, attributes: bool) -> tuple[Path, Path]:
    pfm, tsv = output / f"{stem}-cpu.pfm", output / f"{stem}-cpu.tsv"
    mode = "--dump-direct-attributes" if attributes else "--dump-direct"
    run([str(cpu), str(scene), mode, str(pfm), str(tsv), "--shadow-segment", "offset-origin"])
    return pfm, tsv


def write_uv_fixture(template: Path, multi_scene: Path, output: Path, stem: str,
                     uv_lines: tuple[str, str, str], transform: str) -> Path:
    fixture_dir = output / stem
    fixture_dir.mkdir()
    shutil.copy2(ROOT / "tests/data/hybrid_attribute_albedo.pfm", fixture_dir / "hybrid_attribute_albedo.pfm")
    source_obj = (template.parent / "hybrid_attribute_triangle.obj").read_text(encoding="ascii").splitlines()
    obj_lines = [line for line in source_obj if not line.startswith("vt ")]
    first_vt = next(i for i, line in enumerate(obj_lines) if line.startswith("vn "))
    obj_lines[first_vt:first_vt] = list(uv_lines)
    (fixture_dir / "repeat.obj").write_text("\n".join(obj_lines) + "\n", encoding="ascii")
    scene_text = template.read_text(encoding="ascii")
    scene_text = scene_text.replace("hybrid_attribute_albedo.pfm", "hybrid_attribute_albedo.pfm")
    scene_text = scene_text.replace("uv-transform textured 1.25 0.75 0.13 0.21", f"uv-transform textured {transform}")
    scene_text = scene_text.replace("obj textured hybrid_attribute_triangle.obj", "obj textured repeat.obj")
    second_lamp = multi_scene.read_text(encoding="ascii").splitlines()[-1]
    scene_text += second_lamp + "\n"
    path = fixture_dir / "scene.rt"
    path.write_text(scene_text, encoding="ascii")
    return path


def compare_attributes(cpu: Path, gpu: Path, vert: Path, frag: Path, comp: Path,
                       scene: Path, output: Path, stem: str) -> tuple[int, float]:
    cpu_pfm, cpu_tsv = cpu_direct(cpu, scene, output, stem, True)
    gpu_pfm, gpu_tsv, _ = gpu_direct(gpu, scene, vert, frag, comp, output, stem)
    rows, blocker_t_error = compare(cpu_tsv, gpu_tsv, 5e-5)
    image_error = float(np.max(np.abs(read_pfm(cpu_pfm) - read_pfm(gpu_pfm))))
    if image_error > 5e-5:
        raise RuntimeError(f"{stem} PFM error {image_error:.9g} exceeds 5e-5")
    return rows, image_error


def gpu_direct(gpu: Path, scene: Path, vert: Path, frag: Path, comp: Path, output: Path,
               stem: str, mode: str = "hybrid") -> tuple[Path, Path, str]:
    pfm, tsv = output / f"{stem}-gpu.pfm", output / f"{stem}-gpu.tsv"
    log = run([str(gpu), str(scene), str(vert), str(frag), "--position-mode", "ray-plane",
               "--direct-shadow", str(comp), str(pfm), str(tsv), "--shadow-segment", "offset-origin",
               "--direct-mode", mode])
    return pfm, tsv, log


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=Path, required=True, help="rt_hybrid_primary executable")
    parser.add_argument("--gpu", type=Path, required=True, help="rt_nri_vk_gbuffer_probe executable")
    parser.add_argument("--vert", type=Path, required=True)
    parser.add_argument("--frag", type=Path, required=True)
    parser.add_argument("--comp", type=Path, required=True)
    parser.add_argument("--scene", type=Path, default=ROOT / "tests/data/hybrid_attribute_multilight.rt")
    parser.add_argument("--flat-scene", type=Path, default=ROOT / "tests/data/nri_two_area_lights.rt")
    args = parser.parse_args()
    for name in ("cpu", "gpu", "vert", "frag", "comp", "scene", "flat_scene"):
        setattr(args, name, getattr(args, name).resolve())

    with tempfile.TemporaryDirectory(prefix="nri-vk-direct-attributes-") as temp:
        output = Path(temp)
        cpu_pfm, cpu_tsv = cpu_direct(args.cpu, args.scene, output, "attribute", True)
        gpu_pfm, gpu_tsv, log = gpu_direct(args.gpu, args.scene, args.vert, args.frag, args.comp, output, "attribute")
        if "direct_shadow=ok" not in log:
            raise RuntimeError(f"Vulkan direct path did not report success:\n{log}")
        rows, blocker_t_error = compare(cpu_tsv, gpu_tsv, 5e-5)
        image_error = float(np.max(np.abs(read_pfm(cpu_pfm) - read_pfm(gpu_pfm))))
        if image_error > 5e-5:
            raise RuntimeError(f"textured smooth-normal PFM error {image_error:.9g} exceeds 5e-5")
        full_pfm, full_tsv, full_log = gpu_direct(args.gpu, args.scene, args.vert, args.frag,
                                                  args.comp, output, "attribute-full", "full-ray")
        full_rows, full_t_error = compare(cpu_tsv, full_tsv, 5e-5)
        full_error = float(np.max(np.abs(read_pfm(cpu_pfm) - read_pfm(full_pfm))))
        if full_error > 5e-5:
            raise RuntimeError(f"full-ray textured smooth-normal PFM error {full_error:.9g} exceeds 5e-5")
        cpu_flat_pfm, cpu_flat_tsv = cpu_direct(args.cpu, args.flat_scene, output, "flat", False)
        gpu_flat_pfm, gpu_flat_tsv, _ = gpu_direct(args.gpu, args.flat_scene, args.vert, args.frag,
                                                   args.comp, output, "flat")
        flat_rows, flat_t_error = compare(cpu_flat_tsv, gpu_flat_tsv, 5e-5)
        flat_error = float(np.max(np.abs(read_pfm(cpu_flat_pfm) - read_pfm(gpu_flat_pfm))))
        if flat_error > 2e-6:
            raise RuntimeError(f"legacy flat direct PFM changed by {flat_error:.9g}")
        template = ROOT / "tests/data/hybrid_attribute_triangle.rt"
        multi_scene = ROOT / "tests/data/hybrid_attribute_multilight.rt"
        negative_scene = write_uv_fixture(template, multi_scene, output, "negative-repeat",
                                          ("vt -1.15 -0.6", "vt 1.25 0.5", "vt 0.25 1.5"),
                                          "1.25 0.75 0.13 0.21")
        uv_reference = output / "negative-repeat-cpu-v3.tsv"
        run([str(args.cpu), str(negative_scene), "--dump-gbuffer-reference", str(uv_reference)])
        transformed_u, transformed_v = [], []
        for line in uv_reference.read_text(encoding="ascii").splitlines():
            fields = line.split()
            if len(fields) == 18 and fields[0].isdigit() and int(fields[2]) == 0 and not int(fields[3]) and not int(fields[4]):
                transformed_u.append(float(fields[16]) * 1.25 + 0.13)
                transformed_v.append(float(fields[17]) * 0.75 + 0.21)
        if not transformed_u or min(transformed_u) >= 0.0 or max(transformed_u) <= 1.0 or max(transformed_v) <= 1.0:
            raise RuntimeError("negative-repeat fixture does not cross negative and repeated UV ranges")
        negative_rows, negative_error = compare_attributes(args.cpu, args.gpu, args.vert, args.frag,
                                                           args.comp, negative_scene, output, "negative-repeat")
        seam_scene = write_uv_fixture(template, multi_scene, output, "exact-repeat-seam",
                                      ("vt 0 0", "vt 0 0", "vt 0 0"), "1 1 0 0")
        seam_rows, seam_error = compare_attributes(args.cpu, args.gpu, args.vert, args.frag,
                                                   args.comp, seam_scene, output, "exact-repeat-seam")
        for label, directive, diagnostic in (
                ("normal-map", "normal-map hybrid_attribute_albedo.pfm\n", "does not support normal maps yet"),
                ("opacity-map", "opacity-map hybrid_attribute_albedo.pfm\n",
                 "does not support opacity maps because they change visibility")):
            unsupported_scene = negative_scene.parent / f"unsupported-{label}.rt"
            unsupported_scene.write_text(negative_scene.read_text(encoding="ascii") + directive, encoding="ascii")
            rejected = run([str(args.gpu), str(unsupported_scene), str(args.vert), str(args.frag),
                            "--position-mode", "ray-plane", "--direct-shadow", str(args.comp),
                            str(output / f"unsupported-{label}.pfm"),
                            str(output / f"unsupported-{label}.tsv")], expect_success=False)
            if diagnostic not in rejected:
                raise RuntimeError(f"{label} must be rejected explicitly: {rejected}")
        print(f"attributes_rows={rows} blocker_t_max={blocker_t_error:.9g} textured_smooth_pfm_max={image_error:.9g}")
        print(f"full_ray_rows={full_rows} blocker_t_max={full_t_error:.9g} textured_smooth_pfm_max={full_error:.9g}")
        print(f"flat_rows={flat_rows} blocker_t_max={flat_t_error:.9g} legacy_pfm_max={flat_error:.9g}")
        print(f"negative_repeat_rows={negative_rows} PFM_max={negative_error:.9g}; exact_repeat_seam_rows={seam_rows} PFM_max={seam_error:.9g}")
        print("normal_map=explicitly_rejected opacity_map=explicitly_rejected")
        print(log.strip())
        print(full_log.strip())


if __name__ == "__main__":
    main()
