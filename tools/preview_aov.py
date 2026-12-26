"""Make PNG previews for the raw AOV set written by rt_aov."""
import argparse
import json
import math
from pathlib import Path
import sys

try:
    import numpy as np
    from PIL import Image, ImageDraw
except ImportError as exc:  # Optional preview dependencies use CTest's skip code.
    print(f"AOV preview requires numpy and Pillow: {exc}", file=sys.stderr)
    raise SystemExit(77)


if __package__:
    from .pfm import read_pfm
else:
    from pfm import read_pfm


def _read_ids(path, width, height):
    payload = path.read_bytes()
    count = width * height
    if len(payload) != count * 4:
        raise ValueError(f"{path}: expected {count * 4} ID bytes, got {len(payload)}")
    return np.frombuffer(payload, dtype="<u4").reshape(height, width).copy()


def _id_colors(ids, miss):
    """Stable integer hash colors, with miss black and ID zero bright red."""
    result = np.zeros((*ids.shape, 3), dtype=np.uint8)
    hit = ids != miss
    result[ids == 0] = (255, 72, 72)
    values = ids[hit & (ids != 0)].astype(np.uint64)
    # SplitMix64 finalizer; the low three bytes are deterministic and spread out.
    z = values + np.uint64(0x9E3779B97F4A7C15)
    z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    z ^= z >> np.uint64(31)
    rgb = np.stack(((z >> 16) & 255, (z >> 8) & 255, z & 255), axis=-1).astype(np.uint8)
    rgb[np.all(rgb == 0, axis=-1)] = 1
    result[hit & (ids != 0)] = rgb
    return result


def _depth_preview(depth, miss_mask, mode, depth_range=None):
    values = depth[..., 0].astype(np.float64)
    hit = (~miss_mask) & (values > 0)
    if not np.isfinite(values).all() or np.any(values[~miss_mask] <= 0):
        raise ValueError("hit depths must be finite and positive")
    gray = np.zeros(values.shape, dtype=np.uint8)
    if depth_range is not None:
        near, far = depth_range
        if not np.isfinite(near) or not np.isfinite(far) or near < 0 or far <= near:
            raise ValueError("depth range must be finite with 0 <= near < far")
        if mode == "log":
            low, high = math.log1p(near), math.log1p(far)
            transformed = np.log1p(values[hit])
        else:
            low, high = near, far
            transformed = values[hit]
        if transformed.size:
            mapped = (transformed - low) / (high - low)
            gray[hit] = np.uint8(np.clip(mapped * 255.0 + 0.5, 0, 255))
    else:
        transformed = np.log1p(values[hit]) if mode == "log" else values[hit]
        if transformed.size:
            low, high = float(transformed.min()), float(transformed.max())
            if high == low:
                gray[hit] = 128
            else:
                mapped = (transformed - low) / (high - low)
                gray[hit] = np.uint8(np.clip(mapped * 255.0 + 0.5, 0, 255))
    return np.repeat(gray[..., None], 3, axis=2)


def _rgb8(rgb):
    return np.uint8(np.clip(np.asarray(rgb, dtype=np.float64) * 255.0 + 0.5, 0, 255))


def _position_preview(position, miss_mask, position_range=None):
    values = position.astype(np.float64)
    hit_values = values[~miss_mask]
    result = np.zeros(values.shape, dtype=np.float64)
    if position_range is not None:
        bounds = np.asarray(position_range, dtype=np.float64).reshape(3, 2)
        low, high = bounds[:, 0], bounds[:, 1]
        if not np.isfinite(bounds).all() or np.any(high <= low):
            raise ValueError("position range must provide finite min < max for X, Y, and Z")
        if hit_values.size:
            result[~miss_mask] = (values[~miss_mask] - low) / (high - low)
    elif hit_values.size:
        low = hit_values.min(axis=0)
        span = hit_values.max(axis=0) - low
        varying = span > 0
        result[~miss_mask] = 0.5
        if np.any(varying):
            result[..., varying] = (values[..., varying] - low[varying]) / span[varying]
    return _rgb8(result)


def _linear_to_srgb(rgb):
    x = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 1.0)
    srgb = np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1.0 / 2.4) - 0.055)
    return _rgb8(srgb)


def _position_label(position_range):
    if position_range is None:
        return "World position (RGB axes)"
    bounds = np.asarray(position_range, dtype=np.float64).reshape(3, 2)
    axes = "XYZ"
    return "Position " + " ".join(
        f"{axis}[{low:g},{high:g}]" for axis, (low, high) in zip(axes, bounds))


def _save(path, pixels):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.ascontiguousarray(pixels)).save(path)


def render(prefix, output_dir, depth_mode, overwrite=False, depth_range=None, position_range=None):
    prefix = Path(prefix)
    metadata_path = Path(str(prefix) + ".json")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict):
        raise ValueError(f"{metadata_path}: root must be an object")
    try:
        width, height = metadata["width"], metadata["height"]
        miss = metadata["miss_id"]
        id_format = metadata["id_format"]
        files = metadata["files"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{metadata_path}: missing or invalid AOV fields") from exc
    if type(width) is not int or type(height) is not int or type(miss) is not int:
        raise ValueError(f"{metadata_path}: width, height, and miss_id must be JSON integers")
    if width <= 0 or height <= 0 or not 0 <= miss <= 0xFFFFFFFF:
        raise ValueError(f"{metadata_path}: invalid dimensions or miss ID")
    if not isinstance(files, dict):
        raise ValueError(f"{metadata_path}: files must be an object")
    if id_format != "uint32 little-endian, headerless, row-major top-to-bottom":
        raise ValueError(f"{metadata_path}: unsupported ID layout")

    suffixes = {"material_id": ".material.u32le", "primitive_id": ".primitive.u32le",
                "depth": ".depth.pfm", "position": ".position.pfm", "normal": ".normal.pfm",
                "geometric_normal": ".geometric_normal.pfm", "albedo": ".albedo.pfm", "uv": ".uv.pfm"}

    def channel(name):
        expected = f"<prefix>{suffixes[name]}"
        if files.get(name) != expected:
            raise ValueError(f"{metadata_path}: invalid filename for {name}")
        return prefix.with_name(prefix.name + suffixes[name])

    material = _read_ids(channel("material_id"), width, height)
    primitive = _read_ids(channel("primitive_id"), width, height)
    miss_mask = material == miss
    if not np.array_equal(miss_mask, primitive == miss):
        raise ValueError("material and primitive miss masks differ")
    has_material_names = "materials" in metadata or "material_names" in metadata
    material_names = metadata.get("materials", metadata.get("material_names", []))
    if material_names is None:
        material_names = []
    if not isinstance(material_names, list) or any(not isinstance(name, str) for name in material_names):
        raise ValueError(f"{metadata_path}: materials must be an array of strings")
    material_hits = material[~miss_mask]
    material_count = metadata.get("material_count")
    if material_count is not None:
        if type(material_count) is not int or material_count < 0:
            raise ValueError(f"{metadata_path}: material_count must be a nonnegative JSON integer")
        if has_material_names and material_count != len(material_names):
            raise ValueError(f"{metadata_path}: material_count does not match material names")
        if material_hits.size and int(material_hits.max()) >= material_count:
            raise ValueError("material ID data is outside the metadata material range")
    elif has_material_names and material_hits.size and int(material_hits.max()) >= len(material_names):
        raise ValueError("material ID data is outside the metadata material range")
    primitive_count = metadata.get("primitive_count")
    if primitive_count is not None:
        if type(primitive_count) is not int or primitive_count < 0:
            raise ValueError(f"{metadata_path}: primitive_count must be a nonnegative JSON integer")
        primitive_hits = primitive[~miss_mask]
        if primitive_hits.size and int(primitive_hits.max()) >= primitive_count:
            raise ValueError("primitive ID data is outside the metadata primitive range")
    depth = read_pfm(channel("depth"))
    normal = read_pfm(channel("normal"))
    uv = read_pfm(channel("uv"))
    for name, image in (("depth", depth), ("normal", normal), ("uv", uv)):
        if image.shape != (height, width, 3):
            raise ValueError(f"{name} dimensions {image.shape[1::-1]} do not match metadata {width}x{height}")
        if not np.isfinite(image).all():
            raise ValueError(f"{name} contains non-finite values")

    normal_rgb = (np.clip(normal.astype(np.float64), -1, 1) + 1) * 0.5
    normal_rgb[miss_mask] = 0
    uv_rgb = np.mod(uv[..., :2], 1.0)
    uv_rgb = np.concatenate((uv_rgb, np.zeros((height, width, 1))), axis=2)
    uv_rgb[miss_mask] = 0
    images = {
        "material": _id_colors(material, miss),
        "primitive": _id_colors(primitive, miss),
        "depth": _depth_preview(depth, miss_mask, depth_mode, depth_range),
        "normal": _rgb8(normal_rgb),
        "uv": _rgb8(uv_rgb),
    }
    optional = ("position", "geometric_normal", "albedo")
    present = [name in files for name in optional]
    if any(present) and not all(present):
        raise ValueError(f"{metadata_path}: optional position/geometric_normal/albedo channels must appear together")
    if position_range is not None and not all(present):
        raise ValueError("--position-range requires position/geometric_normal/albedo AOV channels")
    if all(present):
        position = read_pfm(channel("position"))
        geometric_normal = read_pfm(channel("geometric_normal"))
        albedo = read_pfm(channel("albedo"))
        for name, image in (("position", position), ("geometric_normal", geometric_normal), ("albedo", albedo)):
            if image.shape != (height, width, 3):
                raise ValueError(f"{name} dimensions {image.shape[1::-1]} do not match metadata {width}x{height}")
            if not np.isfinite(image).all():
                raise ValueError(f"{name} contains non-finite values")
        geom_rgb = (np.clip(geometric_normal.astype(np.float64), -1, 1) + 1) * 0.5
        geom_rgb[miss_mask] = 0
        albedo_rgb = _linear_to_srgb(albedo)
        albedo_rgb[miss_mask] = 0
        images.update({
            "position": _position_preview(position, miss_mask, position_range),
            "geometric_normal": _rgb8(geom_rgb),
            "albedo": albedo_rgb,
        })
    output_dir = Path(output_dir)
    output_paths = {name: output_dir / f"{name}.png" for name in images}

    depth_label = f"Depth ({depth_mode})" if depth_range is None else f"Depth ({depth_mode}: {depth_range[0]:g}–{depth_range[1]:g})"
    position_label = _position_label(position_range)
    labels = {
        "material": "Material ID", "primitive": "Primitive ID", "depth": depth_label,
        "position": position_label, "normal": "Shading normal", "geometric_normal": "Geometric normal",
        "albedo": "Albedo (sRGB)", "uv": "UV (wrapped)",
    }
    margin, label_h, gap, cols = 8, 22, 12, 3
    rows = (len(images) + cols - 1) // cols
    tiles_width = margin * 2 + cols * width + (cols - 1) * gap
    tiles_height = margin * 2 + rows * (height + label_h) + (rows - 1) * gap
    legend_rows = (len(material_names) + 1) // 2
    legend_height = 24 + legend_rows * 18 if material_names else 0
    sheet = Image.new("RGB", (max(tiles_width, 420), tiles_height + legend_height),
                      (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    for i, name in enumerate(images):
        label = labels[name]
        x = margin + (i % cols) * (width + gap)
        y = margin + (i // cols) * (height + label_h + gap)
        draw.text((x + 2, y + 2), label, fill=(240, 240, 240))
        sheet.paste(Image.fromarray(images[name]), (x, y + label_h))
    if material_names:
        legend_top = tiles_height
        draw.text((margin, legend_top + 4), "Material ID legend (visible pixels)", fill=(240, 240, 240))
        for material_id, material_name in enumerate(material_names):
            col, row = divmod(material_id, max(1, legend_rows))
            x = margin + col * ((sheet.width - 2 * margin) // 2)
            y = legend_top + 24 + row * 18
            color = tuple(_id_colors(np.array([[material_id]], dtype=np.uint32), miss)[0, 0])
            draw.rectangle((x, y + 1, x + 11, y + 12), fill=color)
            safe_name = material_name.encode("ascii", "backslashreplace").decode("ascii")
            count = int(np.count_nonzero(material == material_id))
            draw.text((x + 16, y), f"{material_id}: {safe_name} ({count}px)", fill=(220, 220, 220))
    output_paths["sheet"] = output_dir / "sheet.png"
    existing = [path for path in output_paths.values() if path.exists()]
    if existing and not overwrite:
        raise ValueError(f"refusing to overwrite existing preview output {existing[0]} (pass --overwrite to replace the preview set)")
    for name, pixels in images.items():
        _save(output_paths[name], pixels)
    output_dir.mkdir(parents=True, exist_ok=True)
    sheet.save(output_paths["sheet"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", help="rt_aov output prefix (the matching .json and AOV files are read)")
    parser.add_argument("--output-dir", help="preview directory (default: <prefix>_preview)")
    parser.add_argument("--depth-scale", choices=("linear", "log"), default="linear",
                        help="normalize hit distance linearly or with log1p (default: linear)")
    parser.add_argument("--depth-range", type=float, nargs=2, metavar=("NEAR", "FAR"),
                        help="fixed scene-unit range for consistent depth previews across images")
    parser.add_argument("--position-range", type=float, nargs=6,
                        metavar=("XMIN", "XMAX", "YMIN", "YMAX", "ZMIN", "ZMAX"),
                        help="fixed world-space bounds for consistent position previews across images")
    parser.add_argument("--overwrite", action="store_true", help="replace existing PNGs in the preview set")
    args = parser.parse_args(argv)
    if args.depth_range is not None and (not all(np.isfinite(v) for v in args.depth_range) or
                                         args.depth_range[0] < 0 or args.depth_range[1] <= args.depth_range[0]):
        parser.error("--depth-range requires finite values with 0 <= NEAR < FAR")
    if args.position_range is not None:
        bounds = np.asarray(args.position_range, dtype=np.float64).reshape(3, 2)
        if not np.isfinite(bounds).all() or np.any(bounds[:, 1] <= bounds[:, 0]):
            parser.error("--position-range requires finite X/Y/Z bounds with each min < max")
    prefix = Path(args.prefix)
    output_dir = Path(args.output_dir) if args.output_dir else prefix.with_name(prefix.name + "_preview")
    try:
        render(prefix, output_dir, args.depth_scale, args.overwrite,
               args.depth_range, args.position_range)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
