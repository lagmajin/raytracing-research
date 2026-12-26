"""Convert numbered linear PFM frames into consistently exposed PNG frames."""
import argparse
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile

try:
    import numpy as np
    from PIL import Image
except ImportError as exc:
    print(f"sequence_png requires NumPy and Pillow: {exc}", file=sys.stderr)
    raise SystemExit(77)

if __package__:
    from . import preview
else:
    import preview


def save_png_new(image, destination):
    """Publish a complete PNG without replacing a concurrently-created path."""
    destination = Path(destination)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".sequence-",
                                         suffix=".tmp.png", delete=False) as stream:
            temp = Path(stream.name)
            image.save(stream, format="PNG")
            stream.flush()
            os.fsync(stream.fileno())
        # A hard link atomically creates the destination only if it is absent.
        # The temp and destination share a directory, so they are on one volume.
        try:
            os.link(temp, destination)
        except FileExistsError:
            raise
        except OSError:
            # Filesystems without hard-link support still get no-clobber
            # creation; the complete encoded image is ready before copying.
            with destination.open("xb") as output:
                with temp.open("rb") as source:
                    shutil.copyfileobj(source, output)
                output.flush()
                os.fsync(output.fileno())
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir", type=Path, help="directory containing PFM frames")
    parser.add_argument("--input-pattern", default="frame_{index:04d}.pfm",
                        help="input filename pattern; use {index} (default: %(default)s)")
    parser.add_argument("--start", type=int, default=0, help="first frame index")
    parser.add_argument("--count", type=int, required=True, help="number of consecutive frames")
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--output-pattern", default="frame_{index:04d}.png",
                        help="output filename pattern; use {index} (default: %(default)s)")
    parser.add_argument("--exposure", type=float,
                        help="linear exposure multiplier (same convention as preview.py)")
    parser.add_argument("--exposure-ev", type=float,
                        help="exposure adjustment in stops, multiplied by 2**EV")
    parser.add_argument("--auto-exposure", action="store_true",
                        help="set one sequence-wide geometric-mean luminance to 0.18")
    parser.add_argument("--auto-target", type=float,
                        help="target luminance for --auto-exposure (default: 0.18)")
    parser.add_argument("--tone-map", choices=("linear", "reinhard", "reinhard-luminance"),
                        default="reinhard")
    parser.add_argument("--progress", action="store_true",
                        help="print a completion line for each PNG frame")
    args = parser.parse_args(argv)
    if args.count < 1 or args.start < 0:
        parser.error("count must be positive and start must be non-negative")
    if args.auto_exposure and (args.exposure is not None or args.exposure_ev is not None):
        parser.error("--auto-exposure cannot be combined with --exposure or --exposure-ev")
    if args.auto_target is not None:
        if not args.auto_exposure:
            parser.error("--auto-target requires --auto-exposure")
        if not math.isfinite(args.auto_target) or args.auto_target <= 0:
            parser.error("--auto-target must be finite and positive")
    base_exposure = 1.0 if args.exposure is None else args.exposure
    exposure_ev = 0.0 if args.exposure_ev is None else args.exposure_ev
    if not math.isfinite(base_exposure) or base_exposure < 0 or not math.isfinite(exposure_ev):
        parser.error("exposure must be finite and non-negative, and EV must be finite")
    try:
        exposure = base_exposure * (2.0 ** exposure_ev)
    except OverflowError:
        parser.error("combined exposure is not finite")
    if not math.isfinite(exposure):
        parser.error("combined exposure is not finite")

    input_dir = args.input_dir.resolve()
    requested_output_dir = args.output_dir.absolute()
    probe = requested_output_dir
    while True:
        if probe.is_symlink() and not probe.exists():
            parser.error(f"output directory path contains a dangling symlink: {probe}")
        if probe.parent == probe:
            break
        probe = probe.parent
    output_dir = requested_output_dir.resolve()
    try:
        inputs, outputs, output_entries = [], [], []
        for index in range(args.start, args.start + args.count):
            try:
                input_name = args.input_pattern.format(index=index)
                output_name = args.output_pattern.format(index=index)
            except (KeyError, ValueError, IndexError) as exc:
                parser.error(f"invalid frame pattern: {exc}")
            source = (input_dir / input_name).resolve()
            output_entry = output_dir / output_name
            if output_entry.is_symlink():
                parser.error(f"refusing to use an output symlink: {output_entry}")
            destination = output_entry.resolve()
            try:
                destination.relative_to(output_dir)
            except ValueError:
                parser.error("output pattern must stay inside --output-dir")
            if destination.suffix.lower() != ".png":
                parser.error(f"output pattern must generate .png paths: {destination}")
            if destination == source:
                parser.error("output path must not overwrite a PFM input")
            inputs.append(source)
            outputs.append(destination)
            output_entries.append(output_entry)
        if len(set(outputs)) != len(outputs):
            parser.error("output pattern generates duplicate paths")
        existing = [path for path in output_entries if path.exists() or path.is_symlink()]
        if existing:
            parser.error(f"refusing to overwrite existing output: {existing[0]}")
        if (output_dir.exists() or output_dir.is_symlink()) and not output_dir.is_dir():
            parser.error(f"output directory path is a file: {output_dir}")
        for destination in output_entries:
            parent = destination.parent
            while parent != output_dir:
                if parent.is_symlink() and not parent.exists():
                    parser.error(f"output path is blocked by a dangling symlink: {parent}")
                if (parent.exists() or parent.is_symlink()) and not parent.is_dir():
                    parser.error(f"output path is blocked by a file: {parent}")
                parent = parent.parent

        # Preflight all input files and dimensions before creating any PNG.
        first_shape = None
        log_luminance_sum = 0.0
        positive_luminance_count = 0
        for source in inputs:
            image = preview._read(source)
            if first_shape is None:
                first_shape = image.shape
            elif image.shape != first_shape:
                parser.error(f"frame dimensions differ: {source}")
            if args.auto_exposure:
                luminance = np.sum(np.maximum(image, 0.0) * np.array([0.2126, 0.7152, 0.0722]), axis=-1)
                positive = luminance[luminance > 0]
                if positive.size:
                    log_luminance_sum += float(np.sum(np.log(positive), dtype=np.float64))
                    positive_luminance_count += int(positive.size)

        if args.auto_exposure and positive_luminance_count:
            try:
                target = 0.18 if args.auto_target is None else args.auto_target
                exposure = math.exp(math.log(target) - log_luminance_sum / positive_luminance_count)
            except OverflowError:
                parser.error("computed sequence exposure is not finite")
            if not math.isfinite(exposure):
                parser.error("computed sequence exposure is not finite")

        for frame_number, (source, destination) in enumerate(zip(inputs, outputs), start=1):
            image = preview._read(source)
            pixels = preview.display(image, exposure, args.tone_map)
            destination.parent.mkdir(parents=True, exist_ok=True)
            save_png_new(Image.fromarray(pixels), destination)
            if args.progress:
                print(f"wrote frame {frame_number}/{len(outputs)}: {destination.name}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"wrote {len(outputs)} PNG frames to {output_dir} "
          f"(exposure={exposure:.9g}, tone-map={args.tone_map})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
