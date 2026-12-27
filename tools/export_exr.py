"""Write linear RGB PFM (and optional rt_aov PFM planes) to float32 OpenEXR."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

try:
    import mitsuba as mi
    import numpy as np
except ImportError as exc:
    print(f"export_exr requires Mitsuba 3 and NumPy: {exc}", file=sys.stderr)
    raise SystemExit(77)


if __package__:
    from .pfm import read_pfm
else:
    from pfm import read_pfm

ID_FORMAT = "uint32 little-endian, headerless, row-major top-to-bottom"
ID_SUFFIXES = {"primitive_id": ".primitive.u32le", "material_id": ".material.u32le"}


def encode_u32_halves(values):
    """Split uint32 IDs into exactly representable float32 high/low halves."""
    ids = np.asarray(values, dtype=np.uint32)
    return (ids >> np.uint32(16)).astype(np.float32), (ids & np.uint32(0xffff)).astype(np.float32)


def _read_metadata(prefix, width, height):
    metadata_path = Path(str(prefix) + ".json")
    if not metadata_path.exists():
        return metadata_path, None, {}
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid AOV metadata {metadata_path}: {exc}") from exc
    if not isinstance(metadata, dict):
        raise ValueError(f"invalid AOV metadata {metadata_path}: root must be an object")
    if type(metadata.get("width")) is not int or type(metadata.get("height")) is not int:
        raise ValueError("AOV metadata width and height must be JSON integers")
    if (metadata["width"], metadata["height"]) != (width, height):
        raise ValueError("AOV metadata dimensions do not match beauty image")
    files = metadata.get("files", {})
    if not isinstance(files, dict):
        raise ValueError("AOV metadata files must be an object")
    return metadata_path, metadata, files


def _read_ids(path, width, height):
    try:
        ids = np.fromfile(path, dtype="<u4")
    except OSError as exc:
        raise ValueError(f"cannot read ID AOV {path}: {exc}") from exc
    if ids.size != width * height:
        raise ValueError(f"{path}: expected {width * height} uint32 IDs, found {ids.size}")
    return ids.reshape((height, width))


def export(input_path, output_path, aov_prefix=None, overwrite=False, denoise_prefix=None):
    beauty = read_pfm(input_path, dtype=np.float32)
    channels = [beauty]
    names = ["R", "G", "B"]
    protected = {Path(input_path).resolve()}
    if aov_prefix is not None and denoise_prefix is not None:
        raise ValueError("--aov-prefix and --denoise-prefix cannot be combined")
    if denoise_prefix is not None:
        guide_paths = {"albedo": Path(str(denoise_prefix) + ".albedo.pfm"),
                       "normal": Path(str(denoise_prefix) + ".normal.pfm")}
        if any(not path.is_file() for path in guide_paths.values()):
            raise ValueError("denoise guide requires both .albedo.pfm and .normal.pfm")
        guides = {name: read_pfm(path, dtype=np.float32) for name, path in guide_paths.items()}
        for name, image in guides.items():
            if image.shape[:2] != beauty.shape[:2]:
                raise ValueError(f"{name} denoise guide dimensions do not match beauty image")
        channels.extend((guides["albedo"], guides["normal"]))
        names.extend(("albedo.R", "albedo.G", "albedo.B",
                      "normal.X", "normal.Y", "normal.Z"))
        protected.update(path.resolve() for path in guide_paths.values())
    if aov_prefix is not None:
        prefix = Path(aov_prefix)
        metadata_path, metadata, file_map = _read_metadata(prefix, beauty.shape[1], beauty.shape[0])
        if metadata is not None:
            protected.add(metadata_path.resolve())

        base_suffixes = {"depth": ".depth.pfm", "normal": ".normal.pfm", "uv": ".uv.pfm"}
        base_keys = [name in file_map for name in base_suffixes]
        if metadata is not None and any(base_keys) and not all(base_keys):
            raise ValueError("AOV metadata has an incomplete depth/normal/uv set")
        use_base = metadata is None or all(base_keys)
        if use_base:
            old_paths = {name: Path(str(prefix) + suffix) for name, suffix in base_suffixes.items()}
            if metadata is not None:
                for name, suffix in base_suffixes.items():
                    if file_map[name] != f"<prefix>{suffix}":
                        raise ValueError(f"AOV metadata has an unexpected filename for {name}")
            depth, normal, uv = (read_pfm(old_paths[name], dtype=np.float32)
                                 for name in ("depth", "normal", "uv"))
            for name, image in (("depth", depth), ("normal", normal), ("uv", uv)):
                if image.shape[:2] != beauty.shape[:2]:
                    raise ValueError(f"{name} AOV dimensions do not match beauty image")
            channels.extend((depth[..., :1], normal, uv[..., :2]))
            names.extend(("depth", "normal.X", "normal.Y", "normal.Z", "uv.U", "uv.V"))
            protected.update(path.resolve() for path in old_paths.values())

        new_suffixes = {"position": ".position.pfm", "geometric_normal": ".geometric_normal.pfm",
                        "albedo": ".albedo.pfm"}
        new_paths = {name: Path(str(prefix) + suffix) for name, suffix in new_suffixes.items()}
        keys = [name in file_map for name in new_suffixes]
        if metadata is not None and any(keys) and not all(keys):
            raise ValueError("AOV metadata has an incomplete position/geometric_normal/albedo set")
        metadata_claims_new = all(keys)
        if metadata_claims_new:
            for name, suffix in new_suffixes.items():
                if file_map[name] != f"<prefix>{suffix}":
                    raise ValueError(f"AOV metadata has an unexpected filename for {name}")
        present = [path.exists() for path in new_paths.values()]
        if metadata is not None and not metadata_claims_new:
            # The metadata explicitly describes a legacy set; unlisted files
            # are stale regardless of whether they form a complete new set.
            present = [False] * len(new_paths)
        elif any(present) and not all(present):
            raise ValueError("position, geometric_normal, and albedo AOV files must be supplied together")
        if metadata_claims_new and not all(present):
            raise ValueError("AOV metadata declares position/geometric_normal/albedo, but a file is missing")
        # An existing metadata file is authoritative: extra adjacent PFM files
        # not declared there may be stale outputs from another AOV generation.
        if all(present) and (not metadata_path.exists() or metadata_claims_new):
            extra = {name: read_pfm(path, dtype=np.float32) for name, path in new_paths.items()}
            for name, image in extra.items():
                if image.shape[:2] != beauty.shape[:2]:
                    raise ValueError(f"{name} AOV dimensions do not match beauty image")
            channels.extend((extra["position"], extra["geometric_normal"], extra["albedo"]))
            names.extend(("position.X", "position.Y", "position.Z",
                          "geometric_normal.X", "geometric_normal.Y", "geometric_normal.Z",
                          "albedo.R", "albedo.G", "albedo.B"))
            protected.update(path.resolve() for path in new_paths.values())

        id_keys = [key in file_map for key in ID_SUFFIXES]
        if metadata is not None and any(id_keys) and not all(id_keys):
            raise ValueError("AOV metadata has an incomplete primitive/material ID set")
        if metadata is not None and all(id_keys):
            if metadata.get("id_format") != ID_FORMAT or type(metadata.get("miss_id")) is not int or metadata["miss_id"] != 0xffffffff:
                raise ValueError("AOV metadata must declare uint32 little-endian IDs and miss_id 0xffffffff")
            primitive_count = metadata.get("primitive_count")
            materials = metadata.get("materials")
            material_count = metadata.get("material_count", len(materials) if isinstance(materials, list) else None)
            if type(primitive_count) is not int or primitive_count < 0:
                raise ValueError("AOV ID metadata must declare a non-negative primitive_count")
            if materials is not None and (not isinstance(materials, list) or
                                          any(not isinstance(name, str) for name in materials)):
                raise ValueError("AOV materials must be an array of names")
            if type(material_count) is not int or material_count < 0:
                raise ValueError("AOV ID metadata must declare a non-negative material_count or materials array")
            if materials is not None and material_count is not None and len(materials) != material_count:
                raise ValueError("AOV material_count does not match material names")
            for key, suffix in ID_SUFFIXES.items():
                if file_map[key] != f"<prefix>{suffix}":
                    raise ValueError(f"AOV metadata has an unexpected filename for {key}")
                path = Path(str(prefix) + suffix)
                ids = _read_ids(path, beauty.shape[1], beauty.shape[0])
                limit = primitive_count if key == "primitive_id" else material_count
                visible = ids[ids != np.uint32(metadata["miss_id"])]
                if type(limit) is int and visible.size and int(visible.max()) >= limit:
                    raise ValueError(f"{key} data is outside its metadata range")
                high, low = encode_u32_halves(ids)
                channels.extend((high[..., None], low[..., None]))
                names.extend((f"{key}.hi16", f"{key}.lo16"))
                protected.add(path.resolve())
    image = np.concatenate(channels, axis=2) if aov_prefix is not None or denoise_prefix is not None else beauty
    mi.set_variant("scalar_rgb")
    bitmap = mi.Bitmap(image, mi.Bitmap.PixelFormat.MultiChannel, channel_names=names)
    output_path = Path(output_path)
    if output_path.suffix.lower() != ".exr":
        raise ValueError("output filename must end in .exr")
    if output_path.resolve() in protected:
        raise ValueError("output path must not overwrite an input")
    if output_path.exists() and not overwrite:
        raise ValueError(f"refusing to overwrite existing EXR output {output_path} (pass --overwrite to replace it)")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{output_path.stem}.", suffix=".exr",
                                          dir=str(output_path.parent))
    os.close(fd)
    temporary_path = Path(temporary_name)
    try:
        bitmap.write(str(temporary_path), mi.Bitmap.FileFormat.OpenEXR)
        os.replace(temporary_path, output_path)
    finally:
        try:
            temporary_path.unlink()
        except FileNotFoundError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="linear RGB PFM")
    parser.add_argument("output", help="output .exr file")
    parser.add_argument("--aov-prefix", help="rt_aov or DXR probe-7 prefix; adds declared float AOVs and exact uint32 ID halves")
    parser.add_argument("--denoise-prefix", help="CPU/DXR --denoise-aov prefix; adds albedo and normal guide layers")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing EXR at the output path")
    args = parser.parse_args(argv)
    try:
        export(args.input, args.output, args.aov_prefix, args.overwrite, args.denoise_prefix)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
