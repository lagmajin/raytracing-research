"""Convert common 8-bit images to linear RGB or grayscale PFM texture inputs."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile

try:
    import numpy as np
    from PIL import Image, ImageOps
except ImportError as exc:
    print(f"image_to_pfm requires NumPy and Pillow: {exc}", file=sys.stderr)
    raise SystemExit(77)


def load_image(path):
    with Image.open(path) as source:
        if getattr(source, "n_frames", 1) != 1:
            raise ValueError("animated or multi-frame images are not supported")
        if source.mode in ("I", "F", "I;16", "I;16B", "I;16L"):
            raise ValueError("only 8-bit integer image channels are supported; HDR/high-bit images are not")
        oriented = ImageOps.exif_transpose(source)
        has_alpha = "A" in oriented.getbands() or "transparency" in oriented.info
        rgba = np.asarray(oriented.convert("RGBA"), dtype=np.float64) / 255.0
    if rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.shape[0] < 1 or rgba.shape[1] < 1:
        raise ValueError("input must decode to a non-empty image")
    if not np.isfinite(rgba).all():
        raise ValueError("input image contains non-finite values")
    return rgba, has_alpha


def srgb_to_linear(rgb):
    return np.where(rgb <= 0.04045, rgb / 12.92,
                    ((rgb + 0.055) / 1.055) ** 2.4)


def convert(rgba, has_alpha, source_space, channel, alpha_mode, background):
    alpha = rgba[..., 3:4]
    if channel == "alpha":
        return alpha[..., 0], "Pf"
    if has_alpha and alpha_mode == "error":
        raise ValueError("input has transparency; choose --alpha ignore or --alpha composite")
    rgb = rgba[..., :3]
    if source_space == "srgb":
        rgb = srgb_to_linear(rgb)
    if has_alpha and alpha_mode == "composite":
        bg = np.asarray(background, dtype=np.float64).reshape((1, 1, 3))
        rgb = rgb * alpha + bg * (1.0 - alpha)
    if not np.isfinite(rgb).all() or np.any(rgb < 0):
        raise ValueError("converted RGB values must be finite and non-negative")
    return rgb, "PF"


def write_pfm(output, image, magic, overwrite):
    output = Path(output)
    if magic == "PF":
        if image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("RGB PFM data must have three channels")
        height, width, _ = image.shape
    else:
        if image.ndim != 2:
            raise ValueError("grayscale PFM data must have one channel")
        height, width = image.shape
    values = np.asarray(image, dtype=np.float64)
    if not np.isfinite(values).all() or np.any(np.abs(values) > np.finfo(np.float32).max):
        raise ValueError("PFM output values must be finite float32 values")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and not overwrite:
        raise FileExistsError(f"refusing to overwrite existing output: {output}")
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".image-to-pfm-",
                                         suffix=".tmp.pfm", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(f"{magic}\n{width} {height}\n-1.0\n".encode("ascii"))
            stream.write(np.ascontiguousarray(values[::-1], dtype="<f4").tobytes())
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            os.replace(temp, output)
        else:
            try:
                os.link(temp, output)
            except FileExistsError:
                raise FileExistsError(f"refusing to overwrite existing output: {output}")
            except OSError:
                # Preserve no-clobber semantics on filesystems without hard links.
                with output.open("xb") as destination, temp.open("rb") as source:
                    shutil.copyfileobj(source, destination)
                    destination.flush()
                    os.fsync(destination.fileno())
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="8-bit image readable by Pillow")
    parser.add_argument("output", type=Path, help="PFM output path")
    parser.add_argument("--source-space", choices=("srgb", "linear"), default="srgb",
                        help="interpret RGB samples as sRGB encoded values or linear values (default: srgb)")
    parser.add_argument("--channel", choices=("rgb", "alpha"), default="rgb",
                        help="write linear RGB texture data or the source alpha as Pf grayscale")
    parser.add_argument("--alpha", choices=("error", "ignore", "composite"), default="error",
                        help="RGB mode transparency handling (default: reject transparent images)")
    parser.add_argument("--background", nargs=3, type=float, default=(0.0, 0.0, 0.0),
                        metavar=("R", "G", "B"), help="linear background for --alpha composite")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing PFM output")
    args = parser.parse_args(argv)
    background = np.asarray(args.background, dtype=np.float64)
    if not np.isfinite(background).all() or np.any(background < 0) or np.any(background > 1):
        parser.error("--background components must be finite values in [0,1]")
    source = args.input.resolve()
    requested_output = args.output.absolute()
    probe = requested_output
    while True:
        if probe.is_symlink() and not probe.exists():
            parser.error(f"output path contains a dangling symlink: {probe}")
        if probe.parent == probe:
            break
        probe = probe.parent
    output = requested_output.resolve()
    if source == output:
        parser.error("output path must differ from input path")
    if output.exists() and not args.overwrite:
        parser.error(f"refusing to overwrite existing output: {output}")
    try:
        rgba, has_alpha = load_image(source)
        image, magic = convert(rgba, has_alpha, args.source_space, args.channel,
                               args.alpha, background)
        write_pfm(output, image, magic, args.overwrite)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"wrote {magic} {image.shape[1]}x{image.shape[0]} linear PFM -> {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
