"""Convert linear PFM data to an sRGB PNG preview or compare two PFM images."""
import argparse
import math
import os
from pathlib import Path
import sys
import tempfile

try:
    import numpy as np
    from PIL import Image, ImageDraw
except ImportError as exc:  # CTest uses 77 to mark an optional dependency as skipped.
    print(f"preview requires numpy and Pillow: {exc}", file=sys.stderr)
    raise SystemExit(77)

if __package__:
    from .pfm import read_pfm
else:
    from pfm import read_pfm


def display(rgb, exposure=1.0, tone_map="reinhard"):
    """Map linear RGB to 8-bit sRGB; exposure is a linear multiplier."""
    with np.errstate(over="ignore", invalid="ignore"):
        x = np.maximum(np.asarray(rgb, dtype=np.float64) * exposure, 0.0)
    if not np.isfinite(x).all():
        raise ValueError("exposure produced NaN or infinity")
    if tone_map == "aces":
        try:
            import PyOpenColorIO as ocio
        except ImportError:
            sys.path.append(str(Path(__file__).resolve().parents[1] / "build/ocio-python"))
            try:
                import PyOpenColorIO as ocio
            except ImportError as exc:
                raise ValueError("ACES requires pip install opencolorio==2.6.0") from exc
        try:
            config = ocio.Config.CreateFromBuiltinConfig("cg-config-v4.0.0_aces-v2.0_ocio-v2.5")
            processor = config.getProcessor("Linear Rec.709 (sRGB)", "sRGB - Display",
                                            "ACES 2.0 - SDR 100 nits (Rec.709)",
                                            ocio.TRANSFORM_DIR_FORWARD).getDefaultCPUProcessor()
            encoded = np.ascontiguousarray(np.minimum(x, np.finfo(np.float32).max), dtype=np.float32)
            processor.applyRGB(encoded.reshape(-1, 3))
        except ocio.Exception as exc:
            raise ValueError(f"ACES transform failed (use opencolorio==2.6.0): {exc}") from exc
        if not np.isfinite(encoded).all():
            raise ValueError("ACES produced nonfinite RGB")
        return np.rint(np.clip(encoded, 0, 1)*255).astype(np.uint8)
    if tone_map == "reinhard":
        # x/(1+x) tends to one for large finite x. Avoid overflowing the
        # denominator by evaluating the reciprocal form above one.
        mapped = np.empty_like(x)
        large = x > 1.0
        mapped[large] = 1.0 / (1.0 + 1.0 / x[large])
        mapped[~large] = x[~large] / (1.0 + x[~large])
        x = mapped
    elif tone_map == "reinhard-luminance":
        lum = np.sum(x * np.array([0.2126, 0.7152, 0.0722]), axis=-1)
        factor = np.empty_like(lum)
        large = lum > 1.0
        factor[~large] = 1.0 / (1.0 + lum[~large])
        inverse_lum = 1.0 / lum[large]
        factor[large] = inverse_lum / (1.0 + inverse_lum)
        x = x * factor[..., None]
    elif tone_map != "linear":
        raise ValueError(f"unknown tone map: {tone_map}")
    # IEC 61966-2-1 transfer function, applied after tone mapping in linear light.
    # Values above one are clipped to white by the 8-bit display anyway; clamp
    # before multiplying by 255 so large finite linear values cannot overflow.
    x = np.minimum(x, 1.0)
    x = np.where(x <= 0.0031308, 12.92*x, 1.055*np.power(x, 1/2.4)-0.055)
    return np.uint8(np.clip(x*255+0.5, 0, 255))


def auto_exposure(rgb, target=0.18):
    """Set geometric-mean scene luminance to target (a practical simple auto mode)."""
    lum = np.sum(np.maximum(rgb, 0) * np.array([0.2126, 0.7152, 0.0722]), axis=-1)
    positive = lum[lum > 0]
    if positive.size == 0:
        return 1.0
    return float(target / np.exp(np.mean(np.log(positive))))


def _read(path):
    image = np.asarray(read_pfm(path), dtype=np.float64)
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"{path}: expected an RGB PFM image")
    if not np.isfinite(image).all():
        raise ValueError(f"{path}: image contains NaN or infinity")
    return image


def save_png_atomic(image, output):
    """Finish a PNG beside its destination, then atomically replace the path."""
    output = Path(output)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".preview-",
                                         suffix=".tmp.png", delete=False) as stream:
            temp = Path(stream.name)
            image.save(stream, format="PNG")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, output)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="linear RGB PFM input")
    parser.add_argument("reference", nargs="?", help="optional second PFM for comparison")
    parser.add_argument("--output", help="PNG path (default depends on mode)")
    parser.add_argument("--exposure", type=float, default=1.0,
                        help="linear exposure multiplier (default: 1; unchanged from comparison mode)")
    parser.add_argument("--exposure-ev", type=float, default=0.0,
                        help="exposure adjustment in stops, multiplied by 2**EV")
    parser.add_argument("--auto-exposure", action="store_true",
                        help="set geometric-mean luminance to 0.18 before EV adjustment")
    parser.add_argument("--auto-target", type=float,
                        help="target luminance for --auto-exposure (default: 0.18)")
    parser.add_argument("--tone-map", choices=("linear", "reinhard", "reinhard-luminance", "aces"),
                        default="reinhard", help="display transform (default: reinhard)")
    parser.add_argument("--diff-scale", type=float, default=10)
    args = parser.parse_args(argv)
    if not math.isfinite(args.exposure) or args.exposure < 0:
        parser.error("--exposure must be finite and non-negative")
    if not math.isfinite(args.exposure_ev):
        parser.error("--exposure-ev must be finite")
    if not math.isfinite(args.diff_scale) or args.diff_scale < 0:
        parser.error("--diff-scale must be finite and non-negative")
    if args.auto_target is not None:
        if not args.auto_exposure:
            parser.error("--auto-target requires --auto-exposure")
        if not math.isfinite(args.auto_target) or args.auto_target <= 0:
            parser.error("--auto-target must be finite and positive")
    try:
        exposure = args.exposure * (2.0 ** args.exposure_ev)
    except OverflowError:
        parser.error("combined exposure is not finite")
    if not math.isfinite(exposure):
        parser.error("combined exposure is not finite")
    try:
        a = _read(args.image)
        if args.reference:
            b = _read(args.reference)
            if a.shape != b.shape:
                parser.error("images must have the same dimensions")
        else:
            b = None
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    output = Path(args.output or ("out/comparison.png" if b is not None else "out/display.png")).resolve()
    input_paths = {Path(args.image).resolve()}
    if args.reference:
        input_paths.add(Path(args.reference).resolve())
    if output in input_paths:
        parser.error("output path must not overwrite an input image")
    if args.auto_exposure:
        exposure *= auto_exposure(a, 0.18 if args.auto_target is None else args.auto_target)
    if not math.isfinite(exposure):
        parser.error("computed exposure is not finite")
    if b is None:
        output.parent.mkdir(parents=True, exist_ok=True)
        save_png_atomic(Image.fromarray(display(a, exposure, args.tone_map)), output)
        return 0
    panels = [Image.fromarray(display(a, exposure, args.tone_map)),
              Image.fromarray(display(b, exposure, args.tone_map)),
              Image.fromarray(_difference_display(a, b, args.diff_scale))]
    w, h = panels[0].size
    canvas = Image.new("RGB", (w*3, h+18), "black")
    draw = ImageDraw.Draw(canvas)
    for i, (panel, label) in enumerate(zip(panels, ("Render", "Reference", "Abs diff"))):
        canvas.paste(panel, (i*w, 18))
        draw.text((i*w+2, 2), label, fill="white")
    output.parent.mkdir(parents=True, exist_ok=True)
    save_png_atomic(canvas, output)
    return 0


def _difference_display(a, b, scale):
    # Overflow here only means the display difference is well above white.
    # Keep the specified clamp while avoiding noisy RuntimeWarnings for a
    # large but finite --diff-scale.
    with np.errstate(over="ignore", invalid="ignore"):
        difference = np.abs(a - b) * scale * 255
    return np.uint8(np.clip(difference, 0, 255))


if __name__ == "__main__":
    raise SystemExit(main())
