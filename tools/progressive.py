"""Render independent CPU/DXR PFM batches and maintain a resumable linear preview."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

try:
    import numpy as np  # noqa: F401 -- merge_films uses NumPy; preserve its skip code.
except ImportError as exc:
    print(f"progressive requires NumPy: {exc}", file=sys.stderr)
    raise SystemExit(77)

import merge_films


MANIFEST = ".progressive.json"
PREVIEW = "preview.pfm"
VERSION = 1
MAX_SCENE_INCLUDE_FILES = 64


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def scene_commands(scene_path):
    """Yield commands with include expansion, shared materials and source paths."""
    material_names = set()
    active = []

    def visit(path):
        path = Path(path).resolve()
        if path in active:
            chain = " -> ".join(str(item) for item in (*active, path))
            raise ValueError(f"cyclic scene include: {chain}")
        if len(active) >= MAX_SCENE_INCLUDE_FILES:
            raise ValueError(f"scene include depth exceeds {MAX_SCENE_INCLUDE_FILES} open files")
        if not path.is_file():
            raise ValueError(f"scene include not found: {path}")
        active.append(path)
        try:
            yield path, 0, None, material_names
            for line_number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
                fields = line.split("#", 1)[0].split()
                if not fields:
                    continue
                if fields[0] == "include":
                    if len(fields) != 2:
                        raise ValueError(f"{path}:{line_number}: include requires one path")
                    child = Path(fields[1])
                    if not child.is_absolute():
                        child = path.parent / child
                    yield from visit(child)
                else:
                    yield path, line_number, fields, material_names
                    if fields[0] == "material" and len(fields) >= 2:
                        material_names.add(fields[1])
        finally:
            active.pop()

    yield from visit(scene_path)


def referenced_assets(scene_path):
    """Hash all recursively included scenes and their relative file references."""
    names = set()
    scene_files, paths = set(), set()
    for current_scene, _line_number, fields, material_names in scene_commands(scene_path):
        scene_files.add(current_scene)
        if fields is None:
            continue
        names = material_names
        op = fields[0]
        asset = None
        if op == "material" and len(fields) >= 4:
            names.add(fields[1])
            if fields[2] == "materialx":
                asset = fields[3]
        elif op == "material" and len(fields) >= 2:
            names.add(fields[1])
        elif op in ("obj", "photometry") and len(fields) >= 3:
            asset = fields[2]
        elif op in ("normal-map", "opacity-map", "envmap") and len(fields) >= 2:
            asset = fields[1]
        elif op == "albedo-map" and len(fields) >= 2:
            asset = fields[2] if fields[1] in names and len(fields) >= 3 else fields[1]
        if asset:
            path = Path(asset)
            if not path.is_absolute():
                path = current_scene.parent / path
            paths.add(path.resolve())
    result = {str(path): sha256(path) for path in sorted(scene_files, key=str)}
    for path in sorted(paths, key=str):
        if not path.is_file():
            raise ValueError(f"scene asset not found: {path}")
        result[str(path)] = sha256(path)
    return result


def selected_dxr_shader(scene_path):
    """Mirror readShader's default CPU-independent DXR path/texture variant choice."""
    medium = False
    checker = False
    alpha_cutout = False
    obj_paths = []
    for current_scene, _line_number, fields, _material_names in scene_commands(scene_path):
        if fields is None:
            continue
        op = fields[0]
        medium |= op == "medium"
        if op in ("albedo-map", "normal-map", "envmap"):
            checker = True
        if op == "opacity-map":
            alpha_cutout = True
        if op == "obj" and len(fields) >= 3:
            path = Path(fields[2])
            if not path.is_absolute():
                path = current_scene.parent / path
            obj_paths.append(path.resolve())
    if not medium and not alpha_cutout:
        for path in obj_paths:
            if obj_has_interpolated_normals(path):
                checker = True
                break
    name = "pathtrace_alpha.dxil" if alpha_cutout else "volume.dxil" if medium else "pathtrace.dxil"
    return name + (".checker" if checker else "")


def obj_has_interpolated_normals(path):
    """Match rt.cpp's complete-normal, non-degenerate triangle test for OBJ faces."""
    vertices = []
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        fields = line.split("#", 1)[0].split()
        if not fields:
            continue
        if fields[0] == "v" and len(fields) >= 4:
            try:
                vertices.append(tuple(map(float, fields[1:4])))
            except ValueError:
                continue
        elif fields[0] == "f" and len(fields) >= 4:
            corners = []
            for ref in fields[1:]:
                parts = ref.split("/")
                try:
                    index = int(parts[0])
                    index = index - 1 if index > 0 else len(vertices) + index
                    position = vertices[index] if 0 <= index < len(vertices) else None
                except (ValueError, IndexError):
                    position = None
                has_normal = len(parts) > 2 and bool(parts[-1])
                corners.append((position, has_normal))
            if any(position is None for position, _ in corners):
                continue
            for corner in range(1, len(corners) - 1):
                triangle = (corners[0], corners[corner], corners[corner + 1])
                if not all(has_normal for _, has_normal in triangle):
                    continue
                a, b, c = (position for position, _ in triangle)
                u = tuple(b[i] - a[i] for i in range(3))
                v = tuple(c[i] - a[i] for i in range(3))
                cross = (u[1]*v[2] - u[2]*v[1], u[2]*v[0] - u[0]*v[2],
                         u[0]*v[1] - u[1]*v[0])
                if sum(value*value for value in cross) > 1e-24:
                    return True
    return False


def config_for(scene, exe, out_args):
    renderer_assets = {}
    if Path(exe).name.casefold().startswith("rt_dxr"):
        shader = Path(exe).parent / selected_dxr_shader(scene)
        if not shader.is_file():
            raise ValueError(f"DXR renderer shader not found: {shader}")
        renderer_assets[str(shader.resolve())] = sha256(shader)
    return {"scene": str(scene), "assets": referenced_assets(scene),
            "exe": str(exe), "exe_sha256": sha256(exe),
            "renderer_assets": renderer_assets, **out_args}


def atomic_json(path, data):
    path = Path(path)
    temp = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".progressive-", suffix=".tmp", delete=False) as stream:
            temp = Path(stream.name)
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.write("\n")
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def read_manifest(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read resume manifest: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise ValueError("unsupported progressive manifest")
    return data


def part_paths(out_dir, index):
    part = Path(out_dir) / f"part_{index:04d}.pfm"
    return part, Path(str(part) + ".json")


def validate_part(part, sidecar, index, spp, seed, depth):
    image = merge_films.read_checked(part)
    info = merge_films.metadata_for(part)
    if info is None or info[2] != spp or info[3] != seed or info[4]:
        raise ValueError(f"part {index} renderer metadata does not match its spp/seed")
    try:
        renderer_json = json.loads(Path(sidecar).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"part {index} renderer metadata is unreadable: {exc}") from exc
    if renderer_json.get("max_depth") != depth:
        raise ValueError(f"part {index} renderer metadata does not match its depth")
    if info[0] is not None and (image.shape[1] != info[0] or image.shape[0] != info[1]):
        raise ValueError(f"part {index} PFM dimensions disagree with renderer metadata")
    return image, sha256(part), sha256(sidecar)


def verify_manifest(out_dir, manifest, config, requested_batches):
    if manifest.get("config") != config:
        raise ValueError("scene, relative assets, executable, or render settings changed since the saved run")
    completed = manifest.get("completed")
    if not isinstance(completed, list):
        raise ValueError("invalid completed batch list in manifest")
    if requested_batches < len(completed):
        raise ValueError("--batches cannot be less than the number of saved batches")
    seen = set()
    accumulator = merge_films.WeightedAccumulator()
    allowed = {MANIFEST}
    for entry in completed:
        if not isinstance(entry, dict):
            raise ValueError("invalid completed batch entry")
        index = entry.get("index")
        if not isinstance(index, int) or index < 0 or index >= requested_batches or index in seen:
            raise ValueError("duplicate or out-of-range batch index in manifest")
        seen.add(index)
        expected_seed = config["seed"] + index
        if entry.get("seed") != expected_seed or entry.get("spp") != config["spp"]:
            raise ValueError(f"saved batch {index} has unexpected seed or spp")
        part, sidecar = part_paths(out_dir, index)
        if not part.is_file() or not sidecar.is_file():
            raise ValueError(f"saved batch {index} is missing its PFM or renderer metadata")
        image, part_hash, sidecar_hash = validate_part(part, sidecar, index, config["spp"],
                                                       expected_seed, config["depth"])
        if entry.get("pfm_sha256") != part_hash or entry.get("json_sha256") != sidecar_hash:
            raise ValueError(f"saved batch {index} changed on disk")
        if entry.get("part") != part.name:
            raise ValueError(f"saved batch {index} has an unexpected filename")
        shape = entry.get("shape")
        if (not isinstance(shape, list) or len(shape) != 3 or shape[2] != 3 or
                any(not isinstance(size, int) or size < 1 for size in shape)):
            raise ValueError(f"saved batch {index} has invalid dimensions")
        if list(image.shape) != shape:
            raise ValueError(f"saved batch {index} dimensions disagree with its manifest")
        accumulator.add(image, config["spp"])
        allowed.update((part.name, sidecar.name))
    if seen != set(range(len(completed))):
        raise ValueError("saved batches are not a contiguous prefix")
    preview = Path(out_dir) / PREVIEW
    preview_hash = manifest.get("preview_sha256")
    staged_previews = [path for path in Path(out_dir).iterdir()
                       if path.name.startswith(".preview-") and path.name.endswith(".tmp.pfm")]
    if staged_previews:
        if len(staged_previews) != 1 or accumulator.mean is None:
            raise ValueError("ambiguous interrupted preview temporary files")
        staged = staged_previews[0]
        expected_hash = merge_films.pfm_sha256(accumulator.mean)
        if staged.is_symlink() or not staged.is_file() or sha256(staged) != expected_hash:
            raise ValueError("interrupted preview temporary is incomplete or unrelated")
        if preview.exists():
            if sha256(preview) not in {preview_hash, expected_hash}:
                raise ValueError("saved preview changed before temporary recovery")
        elif preview_hash is not None:
            raise ValueError("saved preview disappeared before temporary recovery")
        os.replace(staged, preview)
        manifest["preview_sha256"] = expected_hash
        atomic_json(Path(out_dir) / MANIFEST, manifest)
        preview_hash = expected_hash
    if preview_hash is not None and not preview.is_file():
        raise ValueError("saved preview is missing")
    if preview.is_file():
        current_hash = sha256(preview)
        if current_hash != preview_hash:
            # A process can stop after replacing the preview but before recording its hash.
            expected_hash = merge_films.pfm_sha256(accumulator.mean)
            if current_hash != expected_hash:
                raise ValueError("saved preview is changed or incomplete")
            manifest["preview_sha256"] = current_hash
            atomic_json(Path(out_dir) / MANIFEST, manifest)
        preview_image = merge_films.read_checked(preview)
        if accumulator.mean is None or preview_image.shape != accumulator.mean.shape:
            raise ValueError("saved preview dimensions do not match completed batches")
        allowed.add(PREVIEW)
    entries = list(Path(out_dir).iterdir())
    if any(path.is_dir() for path in entries):
        raise ValueError("unexpected directory in progressive output")
    actual = {path.name for path in entries}
    unexpected = actual - allowed
    if unexpected:
        raise ValueError(f"refusing to overwrite unrelated output files: {', '.join(sorted(unexpected))}")
    return completed, accumulator


def refresh_preview(out_dir, manifest, accumulator):
    path = Path(out_dir) / PREVIEW
    expected_hash = merge_films.pfm_sha256(accumulator.mean)
    previous_hash = manifest.get("preview_sha256")
    if path.is_symlink() and not path.exists():
        raise ValueError("refusing to replace a dangling preview symlink")
    if path.exists():
        current_hash = sha256(path)
        if current_hash == expected_hash:
            if previous_hash != expected_hash:
                manifest["preview_sha256"] = expected_hash
                atomic_json(Path(out_dir) / MANIFEST, manifest)
            return
        if current_hash != previous_hash:
            raise ValueError("refusing to overwrite an untracked or changed preview")
    elif previous_hash is not None:
        raise ValueError("saved preview disappeared before update")
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=Path(out_dir), prefix=".preview-",
                                         suffix=".tmp.pfm", delete=False) as stream:
            temp = Path(stream.name)
        merge_films.write_pfm(temp, accumulator.mean)
        # Recheck immediately before replacing the directory entry. Replacing a hardlink
        # leaves its other names untouched, unlike opening the existing preview for write.
        if path.exists():
            if sha256(path) not in {previous_hash, expected_hash}:
                raise ValueError("refusing to replace a preview changed during update")
        elif previous_hash is not None:
            raise ValueError("saved preview disappeared during update")
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    manifest["preview_sha256"] = sha256(path)
    atomic_json(Path(out_dir) / MANIFEST, manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path, help=".rt input scene")
    parser.add_argument("--exe", required=True, type=Path, help="rt_render or rt_dxr")
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--batches", type=int, required=True)
    parser.add_argument("--spp", type=int, required=True, help="spp in each independent batch")
    parser.add_argument("--seed", type=int, required=True, help="first batch seed; each batch increments it")
    parser.add_argument("--depth", type=int, required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if args.batches < 1 or args.spp < 1 or args.depth < 1 or args.seed < 0:
        parser.error("batches, spp, depth must be positive and seed non-negative")
    if args.seed + args.batches - 1 > 0xFFFFFFFFFFFFFFFF:
        parser.error("batch seed range exceeds uint64")
    scene, exe, out_dir = args.scene.resolve(), args.exe.resolve(), args.output_dir.resolve()
    if not scene.is_file() or not exe.is_file():
        parser.error("scene and renderer executable must exist")
    config_args = {"spp": args.spp, "seed": args.seed, "depth": args.depth}
    try:
        config = config_for(scene, exe, config_args)
        manifest_path = out_dir / MANIFEST
        if args.resume:
            if not manifest_path.is_file():
                raise ValueError("--resume requires an existing progressive manifest")
            manifest = read_manifest(manifest_path)
            completed, accumulator = verify_manifest(out_dir, manifest, config, args.batches)
            manifest["target_batches"] = args.batches
        else:
            if out_dir.exists() and any(out_dir.iterdir()):
                raise ValueError("output directory is not empty; use a new directory or --resume")
            out_dir.mkdir(parents=True, exist_ok=True)
            manifest = {"version": VERSION, "config": config, "target_batches": args.batches,
                        "completed": [], "preview_sha256": None}
            atomic_json(manifest_path, manifest)
            completed = []
            accumulator = merge_films.WeightedAccumulator()
        if completed:
            refresh_preview(out_dir, manifest, accumulator)
        for index in range(len(completed), args.batches):
            part, sidecar = part_paths(out_dir, index)
            if part.exists() or sidecar.exists():
                raise ValueError(f"batch {index} output already exists but is not recorded")
            if config_for(scene, exe, config_args) != config:
                raise ValueError("scene, relative asset, or renderer changed during the run")
            command = [str(exe), str(scene), str(part), str(args.spp), str(args.seed + index), str(args.depth)]
            subprocess.run(command, check=True)
            if config_for(scene, exe, config_args) != config:
                raise ValueError("scene, relative asset, or renderer changed while a batch was rendering")
            image, part_hash, sidecar_hash = validate_part(part, sidecar, index,
                                                           args.spp, args.seed + index, args.depth)
            if completed and tuple(image.shape) != tuple(completed[0]["shape"]):
                raise ValueError(f"batch {index} dimensions differ from earlier batches")
            accumulator.add(image, args.spp)
            entry = {"index": index, "seed": args.seed + index, "spp": args.spp,
                     "part": part.name, "shape": list(image.shape),
                     "pfm_sha256": part_hash, "json_sha256": sidecar_hash}
            manifest["completed"].append(entry)
            atomic_json(manifest_path, manifest)
            refresh_preview(out_dir, manifest, accumulator)
            print(f"completed batch {index + 1}/{args.batches}: {part.name} -> {out_dir / PREVIEW}")
        return 0
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
