"""Export binary ID mattes or sampled fractional object coverage PNGs."""
import argparse
import json
from pathlib import Path
import sys

try:
    import numpy as np
    from PIL import Image
except ImportError as exc:
    print(f"id_matte requires numpy and Pillow: {exc}", file=sys.stderr)
    raise SystemExit(77)

if __package__:
    from .preview_aov import _read_ids
else:
    from preview_aov import _read_ids


def parse_color(value):
    text = value.strip()
    try:
        if text.startswith("#"):
            if len(text) != 7:
                raise ValueError
            rgb = tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))
        else:
            fields = text.split(",")
            if len(fields) != 3:
                raise ValueError
            rgb = tuple(int(field.strip(), 10) for field in fields)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("color must be #RRGGBB or R,G,B") from exc
    if any(channel < 0 or channel > 255 for channel in rgb):
        raise argparse.ArgumentTypeError("RGB channels must be in [0, 255]")
    return rgb


def make_matte(prefix, selector, values, invert=False, output=None, overlay=None,
               outline_color=(255, 48, 48), coverage=False):
    prefix = Path(prefix)
    metadata_path = Path(str(prefix) + ".json")
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read AOV metadata {metadata_path}: {exc}") from exc
    if not isinstance(metadata, dict):
        raise ValueError(f"{metadata_path}: root must be an object")

    def metadata_integer(key, default=None):
        if key not in metadata:
            if default is not None:
                return default
            raise ValueError(f"{metadata_path}: missing {key}")
        value = metadata[key]
        if type(value) is not int:
            raise ValueError(f"{metadata_path}: {key} must be a JSON integer")
        return value

    try:
        width, height = metadata_integer("width"), metadata_integer("height")
        miss = metadata_integer("miss_id")
        files = metadata["files"]
        id_format = metadata["id_format"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{metadata_path}: missing or invalid AOV fields") from exc
    if width <= 0 or height <= 0 or miss != 0xFFFFFFFF:
        raise ValueError(f"{metadata_path}: invalid dimensions or unsupported miss ID")
    if id_format != "uint32 little-endian, headerless, row-major top-to-bottom":
        raise ValueError(f"{metadata_path}: unsupported ID format")
    if not isinstance(files, dict):
        raise ValueError(f"{metadata_path}: files must be an object")
    names = metadata.get("materials", metadata.get("material_names"))
    if names is not None and (not isinstance(names, list) or any(not isinstance(n, str) for n in names)):
        raise ValueError(f"{metadata_path}: materials must be an array of names")

    domain = "material" if selector.startswith("material") else "primitive"
    suffix = {"material": ".material.u32le", "primitive": ".primitive.u32le"}[domain]
    key = domain + "_id"
    if files.get(key) != f"<prefix>{suffix}":
        raise ValueError(f"{metadata_path}: missing or invalid {key} filename")
    id_path = prefix.with_name(prefix.name + suffix)
    ids = _read_ids(id_path, width, height)
    other_key = "primitive_id" if domain == "material" else "material_id"
    other_suffix = ".primitive.u32le" if domain == "material" else ".material.u32le"
    if files.get(other_key) != f"<prefix>{other_suffix}":
        raise ValueError(f"{metadata_path}: missing or invalid {other_key} filename")
    other_ids = _read_ids(prefix.with_name(prefix.name + other_suffix), width, height)
    miss_mask = ids == miss
    if not np.array_equal(miss_mask, other_ids == miss):
        raise ValueError("material and primitive miss masks differ")
    material_data = ids if domain == "material" else other_ids
    primitive_data = other_ids if domain == "material" else ids
    material_hit_ids = material_data[material_data != miss]
    primitive_hit_ids = primitive_data[primitive_data != miss]
    if names is not None and material_hit_ids.size and int(material_hit_ids.max()) >= len(names):
        raise ValueError("material ID data is outside the metadata material range")
    material_count = (metadata_integer("material_count") if "material_count" in metadata else
                      len(names) if names is not None else None)
    if material_count is not None:
        if type(material_count) is not int:
            raise ValueError(f"{metadata_path}: material_count must be a JSON integer")
        if names is not None and material_count != len(names):
            raise ValueError(f"{metadata_path}: material_count does not match material names")
        if material_count < 0 or (material_hit_ids.size and int(material_hit_ids.max()) >= material_count):
            raise ValueError("material ID data is outside the metadata material range")
    primitive_count = metadata_integer("primitive_count", None) if "primitive_count" in metadata else None
    primitive_names = metadata.get("primitive_objects")
    if primitive_names is not None and (not isinstance(primitive_names, list) or
                                        any(not isinstance(name, str) for name in primitive_names)):
        raise ValueError(f"{metadata_path}: primitive_objects must be an array of names")
    if primitive_count is not None:
        if type(primitive_count) is not int:
            raise ValueError(f"{metadata_path}: primitive_count must be a JSON integer")
        if primitive_count < 0 or (primitive_hit_ids.size and int(primitive_hit_ids.max()) >= primitive_count):
            raise ValueError("primitive ID data is outside the metadata primitive range")

    runs = metadata.get("primitive_object_runs")
    if "primitive_object_runs" in metadata:
        if ("primitive_objects" in metadata or not isinstance(runs, list) or
                any(not isinstance(r, list) or len(r) != 2 or type(r[0]) is not int or
                    r[0] <= 0 or not isinstance(r[1], str) for r in runs) or
                sum(r[0] for r in runs) != primitive_count or primitive_count > 2**32):
            raise ValueError("invalid primitive_object_runs")
    def membership(ids, selected):
        if selector == "primitive_name" and runs is not None:
            ends = np.cumsum([r[0] for r in runs], dtype=np.uint64)
            flags = np.array([r[1] in selected for r in runs] + [False])
            return flags[np.searchsorted(ends, ids, side="right")]
        return np.isin(ids, np.fromiter(selected, dtype=np.uint32))

    if domain == "material":
        if selector == "material_name":
            if names is None:
                raise ValueError("material names are unavailable in this metadata")
            selected = set()
            for name in values:
                matches = [index for index, candidate in enumerate(names) if candidate == name]
                if not matches:
                    raise ValueError(f"unknown material name: {name}")
                if len(matches) != 1:
                    raise ValueError(f"ambiguous material name {name!r}: found IDs {matches}")
                selected.add(matches[0])
        else:
            if material_count is None:
                raise ValueError("material IDs cannot be range-checked without a material list/count")
            if any(i < 0 or i >= int(material_count) or i == miss for i in values):
                raise ValueError(f"material ID must be in [0, {int(material_count) - 1}]")
            selected = set(values)
    else:
        if selector == "primitive_name" and runs is not None:
            selected = set(values)
            unknown = selected.difference(r[1] for r in runs)
            if unknown:
                raise ValueError(f"unknown primitive object name: {min(unknown)}")
        elif selector == "primitive_name":
            if primitive_names is None or primitive_count is None:
                raise ValueError("primitive names are unavailable in this metadata")
            if len(primitive_names) != primitive_count:
                raise ValueError("primitive object names do not match primitive count")
            selected = set()
            for name in values:
                matches = [index for index, candidate in enumerate(primitive_names) if candidate == name]
                if not matches:
                    raise ValueError(f"unknown primitive object name: {name}")
                selected.update(matches)
        else:
            if any(i < 0 or i >= miss for i in values):
                raise ValueError(f"primitive ID must be in uint32 range [0, {miss - 1}]")
            if primitive_count is not None and any(i >= primitive_count for i in values):
                raise ValueError(f"primitive ID must be in [0, {primitive_count - 1}]")
            selected = set(values)
    if coverage:
        if selector not in ("primitive_name", "material_name"):
            raise ValueError("--coverage requires --object-name or --material-name")
        if overlay is not None:
            raise ValueError("--coverage cannot be combined with --overlay")
        selected_primitives = selected
        if selector == "material_name":
            primitive_materials = metadata.get("primitive_materials")
            if (primitive_materials is None or primitive_count is None or
                    not isinstance(primitive_materials, list) or len(primitive_materials) != primitive_count or
                    any(type(material_id) is not int or material_id < 0 or material_id >= material_count
                        for material_id in primitive_materials)):
                raise ValueError("primitive material mapping is unavailable or invalid in this metadata")
            selected_primitives = {primitive_id for primitive_id, material_id in enumerate(primitive_materials)
                                   if material_id in selected}
        coverage_info = metadata.get("object_coverage")
        if not isinstance(coverage_info, dict):
            raise ValueError("object coverage data is unavailable; rerun rt_aov with --object-coverage-grid N")
        grid = coverage_info.get("grid")
        samples = coverage_info.get("samples_per_pixel")
        if (type(grid) is not int or grid < 1 or grid > 16 or
                type(samples) is not int or samples != grid * grid):
            raise ValueError("object coverage grid and samples_per_pixel are inconsistent")
        if coverage_info.get("record_format") != (
                "uint32 little-endian pixel_index, primitive_id, sample_count; sparse unique pairs"):
            raise ValueError("unsupported object coverage record format")
        if files.get("object_coverage") != "<prefix>.object_coverage.u32le":
            raise ValueError("object coverage filename is missing or invalid")
        coverage_path = prefix.with_name(prefix.name + ".object_coverage.u32le")
        words = np.fromfile(coverage_path, dtype="<u4")
        if words.size % 3:
            raise ValueError("object coverage file has a truncated record")
        records = words.reshape((-1, 3))
        if records.size and (int(records[:, 0].max()) >= width * height or
                             (primitive_count is not None and int(records[:, 1].max()) >= primitive_count) or
                             int(records[:, 2].max()) > samples or int(records[:, 2].min()) == 0):
            raise ValueError("object coverage records contain out-of-range values")
        all_coverage_counts = np.zeros(width * height, dtype=np.uint32)
        if records.size:
            np.add.at(all_coverage_counts, records[:, 0], records[:, 2])
        if all_coverage_counts.size and int(all_coverage_counts.max()) > samples:
            raise ValueError("object coverage records exceed samples_per_pixel")
        coverage_counts = np.zeros(width * height, dtype=np.uint32)
        if records.size:
            pair_keys = records[:, 0].astype(np.uint64) * max(1, primitive_count or 1) + records[:, 1]
            if np.unique(pair_keys).size != pair_keys.size:
                raise ValueError("object coverage contains duplicate pixel/primitive records")
            keep = membership(records[:, 1], selected_primitives)
            np.add.at(coverage_counts, records[keep, 0], records[keep, 2])
        if coverage_counts.size and int(coverage_counts.max()) > samples:
            raise ValueError("selected object coverage exceeds samples_per_pixel")
        mask = coverage_counts.reshape((height, width)).astype(np.float32) / float(samples)
        matched_count = int(np.count_nonzero(mask))
        if invert:
            mask = 1.0 - mask
        coverage_path_resolved = coverage_path.resolve()
    else:
        matched = (~miss_mask) & membership(ids, selected)
        mask = ~matched if invert else matched
        matched_count = int(matched.sum())
        coverage_path_resolved = None
    overlay_path = Path(overlay) if overlay is not None else None
    base = prefix.name + (".matte-outline.png" if overlay_path is not None else ".matte.png")
    result_path = Path(output) if output is not None else prefix.with_name(base)
    if result_path.suffix.lower() != ".png":
        raise ValueError("matte output filename must end in .png")
    protected = {metadata_path.resolve(), id_path.resolve(),
                 prefix.with_name(prefix.name + other_suffix).resolve()}
    if coverage_path_resolved is not None:
        protected.add(coverage_path_resolved)
    if overlay_path is not None:
        protected.add(overlay_path.resolve())
    if result_path.resolve() in protected:
        raise ValueError("matte output must not overwrite an AOV input")
    if result_path.exists():
        raise ValueError(f"refusing to overwrite existing output: {result_path}")
    result_path.parent.mkdir(parents=True, exist_ok=True)
    outline_count = 0
    if overlay_path is None:
        pixels = np.rint(np.clip(mask, 0, 1) * 255).astype(np.uint8)
        Image.fromarray(pixels, mode="L").save(result_path, format="PNG")
    else:
        with Image.open(overlay_path) as source:
            if source.size != (width, height):
                raise ValueError(f"overlay dimensions {source.size} do not match AOV {width}x{height}")
            has_alpha = "A" in source.getbands() or "transparency" in source.info
            pixels = np.asarray(source.convert("RGBA" if has_alpha else "RGB")).copy()
        up = np.zeros_like(mask); up[1:, :] = mask[:-1, :]
        down = np.zeros_like(mask); down[:-1, :] = mask[1:, :]
        left = np.zeros_like(mask); left[:, 1:] = mask[:, :-1]
        right = np.zeros_like(mask); right[:, :-1] = mask[:, 1:]
        edge = mask & ~(up & down & left & right)
        pixels[edge, :3] = outline_color
        if pixels.shape[2] == 4:
            pixels[edge, 3] = 255
        outline_count = int(edge.sum())
        Image.fromarray(pixels, mode="RGBA" if pixels.shape[2] == 4 else "RGB").save(result_path, format="PNG")
    return result_path, matched_count, float(mask.sum()), width * height, outline_count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", help="rt_aov output prefix")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--material-name", action="append", dest="material_names",
                       help="material name to include; repeat for a set")
    group.add_argument("--material-id", type=int, action="append", dest="material_ids",
                       help="material ID to include; repeat for a set")
    group.add_argument("--primitive-id", type=int, action="append", dest="primitive_ids",
                       help="primitive ID to include; repeat for a set")
    group.add_argument("--object-name", action="append", dest="object_names",
                       help="scene object name to include; selects all of its primitive IDs; repeat for a set")
    parser.add_argument("--coverage", action="store_true",
                        help="write fractional object or material coverage; requires --object-name/--material-name and rt_aov --object-coverage-grid")
    parser.add_argument("--invert", action="store_true", help="invert the resulting full-image mask")
    parser.add_argument("--output", help="output PNG (default: <prefix>.matte.png)")
    parser.add_argument("--overlay", help="optional existing PNG; draw the matte's inside outline over it")
    parser.add_argument("--outline-color", type=parse_color, default=(255, 48, 48), metavar="COLOR",
                        help="overlay border color as #RRGGBB or R,G,B (default: #FF3030)")
    args = parser.parse_args(argv)
    selector, values = (("material_name", args.material_names) if args.material_names is not None else
                        ("material_id", args.material_ids) if args.material_ids is not None else
                        ("primitive_id", args.primitive_ids) if args.primitive_ids is not None else
                        ("primitive_name", args.object_names))
    try:
        path, matched, white, total, outline = make_matte(
            args.prefix, selector, values, args.invert, args.output, args.overlay, args.outline_color,
            args.coverage)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    message = (f"wrote {path}; matched_pixels={matched}, "
               f"{'coverage_sum' if args.coverage else 'white_pixels'}={white:g}, total_pixels={total}")
    if args.overlay:
        message += f", outline_pixels={outline}"
    print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
