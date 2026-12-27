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
from rt_scene_assets import referenced_assets, scene_commands


MANIFEST = ".progressive.json"
PREVIEW = "preview.pfm"
VERSION = 1


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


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


def validate_part(part, sidecar, index, spp, seed, depth, camera_sampler="iid", sequence_key=None,
                  sequence_count=None):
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
    if camera_sampler != "iid":
        expected_sampler = {
            "shared-jitter": "shared-jitter",
            "shared-jitter-raster": "shared-jitter",
            "shared-sobol": "shared-sobol",
            "shared-sobol-raster": "shared-sobol-raster",
            "shared-sobol-batch": "shared-sobol-batch",
            "shared-sobol-raster-batch": "shared-sobol-raster-batch",
        }[camera_sampler]
        if renderer_json.get("camera_sampler") != expected_sampler:
            raise ValueError(f"part {index} renderer metadata does not match its camera sampler")
        raster = camera_sampler in ("shared-jitter-raster", "shared-sobol-raster", "shared-sobol-raster-batch")
        if renderer_json.get("cpu_primary_raster_requested") is not raster:
            raise ValueError(f"part {index} renderer metadata does not match its raster sampler")
        if raster and not isinstance(renderer_json.get("cpu_primary_raster_used"), bool):
            raise ValueError(f"part {index} is missing its raster fallback metadata")
        if camera_sampler in ("shared-sobol", "shared-sobol-raster"):
            if renderer_json.get("camera_sequence_index") != index:
                raise ValueError(f"part {index} renderer metadata has a repeated or unexpected sequence index")
            if renderer_json.get("camera_sequence_key") != sequence_key:
                raise ValueError(f"part {index} renderer metadata does not match its sequence key")
        if camera_sampler in ("shared-sobol-batch", "shared-sobol-raster-batch"):
            if renderer_json.get("camera_sequence_index") != index:
                raise ValueError(f"part {index} renderer metadata has an unexpected sequence start")
            if renderer_json.get("camera_sequence_key") != sequence_key:
                raise ValueError(f"part {index} renderer metadata does not match its sequence key")
            if renderer_json.get("camera_sequence_count") != sequence_count or sequence_count != spp:
                raise ValueError(f"part {index} renderer metadata has an unexpected sequence count")
    if info[0] is not None and (image.shape[1] != info[0] or image.shape[0] != info[1]):
        raise ValueError(f"part {index} PFM dimensions disagree with renderer metadata")
    return image, sha256(part), sha256(sidecar)


def verify_manifest(out_dir, manifest, config, requested_batches):
    if manifest.get("config") != config:
        raise ValueError("scene, relative assets, executable, or render settings changed since the saved run")
    completed = manifest.get("completed")
    if not isinstance(completed, list):
        raise ValueError("invalid completed batch list in manifest")
    sequence_batch = config.get("camera_sampler") in ("shared-sobol-batch", "shared-sobol-raster-batch")
    chunk_size = config.get("camera_chunk_size", 1)
    seen = set()
    next_sample = 0
    accumulator = merge_films.WeightedAccumulator()
    allowed = {MANIFEST}
    for entry in completed:
        if not isinstance(entry, dict):
            raise ValueError("invalid completed batch entry")
        index = entry.get("index")
        if not isinstance(index, int) or index < 0 or index >= requested_batches or index in seen:
            raise ValueError("duplicate or out-of-range batch index in manifest")
        seen.add(index)
        batch_spp = entry.get("spp")
        if sequence_batch:
            if index != next_sample or not isinstance(batch_spp, int) or not (1 <= batch_spp <= chunk_size):
                raise ValueError("saved Sobol chunks are not a contiguous, valid sequence prefix")
            if index + batch_spp > requested_batches:
                raise ValueError("--batches cannot be less than the number of saved Sobol samples")
            next_sample += batch_spp
        elif index != len(seen) - 1:
            raise ValueError("saved batches are not a contiguous prefix")
        expected_seed = config["seed"] + index
        expected_spp = batch_spp if sequence_batch else config["spp"]
        if entry.get("seed") != expected_seed or entry.get("spp") != expected_spp:
            raise ValueError(f"saved batch {index} has unexpected seed or spp")
        if config.get("camera_sampler") in ("shared-sobol", "shared-sobol-raster"):
            if entry.get("camera_sequence_index") != index or entry.get("camera_sequence_key") != config["seed"]:
                raise ValueError(f"saved batch {index} has unexpected camera sequence identity")
        if sequence_batch:
            if entry.get("camera_sequence_index") != index or entry.get("camera_sequence_count") != batch_spp or \
                    entry.get("camera_sequence_key") != config["seed"]:
                raise ValueError(f"saved batch {index} has unexpected camera sequence identity")
        part, sidecar = part_paths(out_dir, index)
        if not part.is_file() or not sidecar.is_file():
            raise ValueError(f"saved batch {index} is missing its PFM or renderer metadata")
        image, part_hash, sidecar_hash = validate_part(
            part, sidecar, index, expected_spp, expected_seed, config["depth"],
            config.get("camera_sampler", "iid"), config.get("seed"),
            batch_spp if sequence_batch else None)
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
        accumulator.add(image, expected_spp)
        allowed.update((part.name, sidecar.name))
    if not sequence_batch and seen != set(range(len(completed))):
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
    parser.add_argument("--camera-sampler", choices=("iid", "shared-jitter", "shared-jitter-raster",
                                                       "shared-sobol", "shared-sobol-raster",
                                                       "shared-sobol-batch", "shared-sobol-raster-batch"),
                        default="iid", help="CPU-only camera mode; shared modes require --spp 1")
    parser.add_argument("--chunk-size", type=int, default=1,
                        help="1-spp passes per renderer process for Sobol batch samplers; requires at least 2")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if args.batches < 1 or args.spp < 1 or args.depth < 1 or args.seed < 0:
        parser.error("batches, spp, depth must be positive and seed non-negative")
    if args.camera_sampler != "iid" and args.spp != 1:
        parser.error("shared-jitter camera samplers require --spp 1 per batch")
    if args.chunk_size < 1:
        parser.error("--chunk-size must be positive")
    if args.camera_sampler in ("shared-sobol-batch", "shared-sobol-raster-batch") and args.chunk_size < 2:
        parser.error("Sobol batch samplers require --chunk-size >= 2")
    sequence_batch = args.camera_sampler in ("shared-sobol-batch", "shared-sobol-raster-batch")
    if not sequence_batch and args.chunk_size != 1:
        parser.error("--chunk-size is only available with Sobol batch samplers")
    if args.camera_sampler in ("shared-sobol", "shared-sobol-raster", "shared-sobol-batch",
                               "shared-sobol-raster-batch") and args.batches>8388608:
        parser.error("shared Sobol sequence supports at most 2^23 batches")
    if args.seed + args.batches - 1 > 0xFFFFFFFFFFFFFFFF:
        parser.error("batch seed range exceeds uint64")
    scene, exe, out_dir = args.scene.resolve(), args.exe.resolve(), args.output_dir.resolve()
    if not scene.is_file() or not exe.is_file():
        parser.error("scene and renderer executable must exist")
    if args.camera_sampler != "iid" and Path(exe).name.casefold().startswith("rt_dxr"):
        parser.error("shared-jitter camera samplers are supported only by the CPU renderer")
    config_args = {"spp": args.spp, "seed": args.seed, "depth": args.depth}
    # Preserve the historical config shape for default IID runs so old resume
    # manifests remain valid. Explicit sampler identity fingerprints new runs.
    if args.camera_sampler != "iid":
        config_args["camera_sampler"] = args.camera_sampler
    if sequence_batch:
        config_args["camera_chunk_size"] = args.chunk_size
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
        next_index = (sum(entry["spp"] for entry in completed)
                      if sequence_batch else len(completed))
        while next_index < args.batches:
            index = next_index
            sample_count = min(args.chunk_size, args.batches - index) if sequence_batch else 1
            render_spp = sample_count if sequence_batch else args.spp
            part, sidecar = part_paths(out_dir, index)
            if part.exists() or sidecar.exists():
                raise ValueError(f"batch {index} output already exists but is not recorded")
            if config_for(scene, exe, config_args) != config:
                raise ValueError("scene, relative asset, or renderer changed during the run")
            command = [str(exe), str(scene), str(part), str(render_spp), str(args.seed + index), str(args.depth)]
            if args.camera_sampler == "shared-jitter":
                command.append("--camera-shared-jitter")
            elif args.camera_sampler == "shared-jitter-raster":
                command.append("--camera-shared-jitter-raster")
            elif args.camera_sampler == "shared-sobol":
                command += ["--camera-shared-sobol", str(index), str(args.seed)]
            elif args.camera_sampler == "shared-sobol-raster":
                command += ["--camera-shared-sobol-raster", str(index), str(args.seed)]
            elif args.camera_sampler == "shared-sobol-batch":
                command += ["--camera-shared-sobol-range", str(index), str(sample_count), str(args.seed)]
            elif args.camera_sampler == "shared-sobol-raster-batch":
                command += ["--camera-shared-sobol-raster-range", str(index), str(sample_count), str(args.seed)]
            subprocess.run(command, check=True)
            if config_for(scene, exe, config_args) != config:
                raise ValueError("scene, relative asset, or renderer changed while a batch was rendering")
            image, part_hash, sidecar_hash = validate_part(
                part, sidecar, index, render_spp, args.seed + index, args.depth,
                args.camera_sampler, args.seed,
                sample_count if sequence_batch else None)
            if completed and tuple(image.shape) != tuple(completed[0]["shape"]):
                raise ValueError(f"batch {index} dimensions differ from earlier batches")
            accumulator.add(image, render_spp)
            entry = {"index": index, "seed": args.seed + index, "spp": render_spp,
                     "part": part.name, "shape": list(image.shape),
                     "pfm_sha256": part_hash, "json_sha256": sidecar_hash}
            if args.camera_sampler in ("shared-sobol", "shared-sobol-raster"):
                entry["camera_sequence_index"] = index
                entry["camera_sequence_key"] = args.seed
            if sequence_batch:
                entry["camera_sequence_index"] = index
                entry["camera_sequence_count"] = sample_count
                entry["camera_sequence_key"] = args.seed
            manifest["completed"].append(entry)
            atomic_json(manifest_path, manifest)
            refresh_preview(out_dir, manifest, accumulator)
            next_index += sample_count
            print(f"completed samples {next_index}/{args.batches}: {part.name} -> {out_dir / PREVIEW}")
        return 0
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
