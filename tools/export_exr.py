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


def export(input_path, output_path, aov_prefix=None, overwrite=False):
    beauty = read_pfm(input_path, dtype=np.float32)
    channels = [beauty]
    names = ["R", "G", "B"]
    protected = {Path(input_path).resolve()}
    if aov_prefix is not None:
        prefix = Path(aov_prefix)
        old_paths = {name: Path(str(prefix) + suffix) for name, suffix in (
            ("depth", ".depth.pfm"), ("normal", ".normal.pfm"), ("uv", ".uv.pfm"))}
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
        metadata_path = Path(str(prefix) + ".json")
        metadata_claims_new = False
        if metadata_path.exists():
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(f"invalid AOV metadata {metadata_path}: {exc}") from exc
            if not isinstance(metadata, dict):
                raise ValueError(f"invalid AOV metadata {metadata_path}: root must be an object")
            if type(metadata.get("width")) is not int or type(metadata.get("height")) is not int:
                raise ValueError("AOV metadata width and height must be JSON integers")
            if (metadata.get("width"), metadata.get("height")) != (beauty.shape[1], beauty.shape[0]):
                raise ValueError("AOV metadata dimensions do not match beauty image")
            file_map = metadata.get("files", {})
            if not isinstance(file_map, dict):
                raise ValueError("AOV metadata files must be an object")
            base_suffixes = {"depth": ".depth.pfm", "normal": ".normal.pfm", "uv": ".uv.pfm"}
            base_keys = [name in file_map for name in base_suffixes]
            if any(base_keys) and not all(base_keys):
                raise ValueError("AOV metadata has an incomplete depth/normal/uv set")
            if all(base_keys):
                for name, suffix in base_suffixes.items():
                    if file_map[name] != f"<prefix>{suffix}":
                        raise ValueError(f"AOV metadata has an unexpected filename for {name}")
            keys = [name in file_map for name in new_suffixes]
            if any(keys) and not all(keys):
                raise ValueError("AOV metadata has an incomplete position/geometric_normal/albedo set")
            metadata_claims_new = all(keys)
            if metadata_claims_new:
                for name, suffix in new_suffixes.items():
                    if file_map[name] != f"<prefix>{suffix}":
                        raise ValueError(f"AOV metadata has an unexpected filename for {name}")

        present = [path.exists() for path in new_paths.values()]
        if metadata_path.exists() and not metadata_claims_new:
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
    image = np.concatenate(channels, axis=2) if aov_prefix is not None else beauty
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
    parser.add_argument("--aov-prefix", help="rt_aov prefix; adds depth, normal, and UV, plus a complete position/geometric-normal/albedo set when present")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing EXR at the output path")
    args = parser.parse_args(argv)
    try:
        export(args.input, args.output, args.aov_prefix, args.overwrite)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
