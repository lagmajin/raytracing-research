"""Merge independent linear RGB PFM film batches using their spp as weights."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

try:
    import numpy as np
except ImportError as exc:
    print(f"merge_films requires NumPy: {exc}", file=sys.stderr)
    raise SystemExit(77)

from pfm import read_pfm


def _positive_json_int(data, key, *, optional=False):
    value = data.get(key) if optional else data[key]
    if optional and value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{key} must be a positive JSON integer")
    return value


def metadata_for(path):
    sidecar = Path(str(path) + ".json")
    if not sidecar.exists():
        return None
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("renderer metadata must be a JSON object")
        spp = _positive_json_int(data, "spp")
        width = _positive_json_int(data, "width", optional=True)
        height = _positive_json_int(data, "height", optional=True)
        seed = data.get("seed")
        if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool) or seed < 0):
            raise ValueError("seed must be a non-negative JSON integer")
        variable_spp = data.get("variable_spp", False)
        if not isinstance(variable_spp, bool):
            raise ValueError("variable_spp must be a JSON boolean")
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid renderer metadata {sidecar}: {exc}") from exc
    if (width is None) != (height is None):
        raise ValueError(f"width and height must be specified together in {sidecar}")
    return width, height, spp, seed, variable_spp


def write_pfm(path, image):
    image = np.asarray(image, dtype=np.float64)
    if image.ndim != 3 or image.shape[2] != 3 or not np.isfinite(image).all():
        raise ValueError("output image must be finite HxWx3")
    if np.any(np.abs(image) > np.finfo(np.float32).max):
        raise ValueError("output values exceed the PFM float32 range")
    pixels = np.ascontiguousarray(image[::-1], dtype="<f4")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        stream.write(f"PF\n{image.shape[1]} {image.shape[0]}\n-1.0\n".encode("ascii"))
        stream.write(pixels.tobytes())


def pfm_sha256(image):
    """Hash the exact renderer-compatible PFM encoding without a frame-sized copy."""
    image = np.asarray(image, dtype=np.float64)
    if image.ndim != 3 or image.shape[2] != 3 or not np.isfinite(image).all():
        raise ValueError("output image must be finite HxWx3")
    if np.any(np.abs(image) > np.finfo(np.float32).max):
        raise ValueError("output values exceed the PFM float32 range")
    digest = hashlib.sha256()
    digest.update(f"PF\n{image.shape[1]} {image.shape[0]}\n-1.0\n".encode("ascii"))
    for row in image[::-1]:
        digest.update(np.ascontiguousarray(row, dtype="<f4").tobytes())
    return digest.hexdigest()


def read_checked(path, expected_shape=None):
    try:
        image = read_pfm(path, dtype=np.float64)
    except (OSError, ValueError, OverflowError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"{path}: expected RGB PFM")
    if expected_shape is not None and image.shape != expected_shape:
        raise ValueError(f"{path}: dimensions {image.shape[1]}x{image.shape[0]} do not match")
    return image


class WeightedAccumulator:
    """Incremental float64 weighted mean, shared by merge and progressive rendering."""
    def __init__(self, track_variance=False):
        self.mean = None
        self.total_spp = 0
        self.batch_count = 0
        self.scatter = None
        self.track_variance = track_variance

    def add(self, image, spp):
        if not isinstance(spp, int) or spp < 1:
            raise ValueError("spp weights must be positive integers")
        image = np.asarray(image, dtype=np.float64)
        if image.ndim != 3 or image.shape[2] != 3 or not np.isfinite(image).all():
            raise ValueError("input must be a finite HxWx3 image")
        if self.mean is None:
            self.mean = image.copy()
            self.total_spp = spp
            self.batch_count = 1
            if self.track_variance:
                self.scatter = np.zeros(image.shape, dtype=np.float64)
            return self.mean
        if image.shape != self.mean.shape:
            raise ValueError("input image dimensions do not match")
        next_total = self.total_spp + spp
        with np.errstate(over="ignore", invalid="ignore"):
            delta = image - self.mean
            self.mean += delta * (float(spp) / next_total)
            if self.track_variance:
                self.scatter += spp * delta * (image - self.mean)
        if not np.isfinite(self.mean).all():
            raise ValueError("weighted result is non-finite")
        self.total_spp = next_total
        self.batch_count += 1
        return self.mean


def merge(inputs, weights, output, stderr_path=None):
    resolved = [Path(path).resolve() for path in inputs]
    if len(set(resolved)) != len(resolved):
        raise ValueError("input paths must be unique")
    out = Path(output).resolve()
    err = Path(stderr_path).resolve() if stderr_path else None
    if out in resolved or (err is not None and (err in resolved or err == out)):
        raise ValueError("output paths must be distinct from each other and all inputs")
    if len(inputs) < 1 or len(inputs) != len(weights) or any(int(n) != n or n < 1 for n in weights):
        raise ValueError("provide one positive integer spp weight for each input")
    if err is not None and len(inputs) < 2:
        raise ValueError("standard error requires at least two independent batches")

    accumulator = WeightedAccumulator(track_variance=err is not None)
    for path, spp in zip(inputs, weights):
        image = read_checked(path, accumulator.mean.shape if accumulator.mean is not None else None)
        accumulator.add(image, spp)
    mean = accumulator.mean
    height, width = mean.shape[:2]
    write_pfm(out, mean)

    if err is not None:
        # Pooled per-sample variance, followed by the standard error of the weighted mean.
        variance = accumulator.scatter / (accumulator.batch_count - 1)
        standard_error = np.sqrt(variance / accumulator.total_spp)
        write_pfm(err, standard_error)
    return width, height, accumulator.total_spp


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="independent PFM batch images")
    parser.add_argument("--output", "-o", required=True, type=Path, help="merged linear RGB PFM")
    parser.add_argument("--spp", nargs="+", type=int,
                        help="one explicit sample count per input; otherwise read each .pfm.json")
    parser.add_argument("--stderr", type=Path, help="optional per-pixel standard-error PFM")
    args = parser.parse_args(argv)
    if args.spp is not None and len(args.spp) != len(args.inputs):
        parser.error("--spp must provide exactly one count per input")
    try:
        records = [metadata_for(path) for path in args.inputs]
        weights = args.spp if args.spp is not None else [record[2] if record else None for record in records]
        if any(weight is None for weight in weights):
            raise ValueError("each input needs --spp or a renderer .pfm.json sidecar")
        seeds = [record[3] for record in records if record is not None and record[3] is not None]
        if len(set(seeds)) != len(seeds):
            raise ValueError("renderer sidecars contain duplicate seeds; batches are not independent")
        for path, record in zip(args.inputs, records):
            if record is not None:
                if record[4]:
                    raise ValueError(f"{path}: variable_spp sidecar cannot use one uniform batch weight")
                image = read_checked(path)
                if record[0] is not None and (image.shape[1] != record[0] or image.shape[0] != record[1]):
                    raise ValueError(f"{path}: PFM dimensions disagree with its .pfm.json sidecar")
        width, height, total_spp = merge(args.inputs, weights, args.output, args.stderr)
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    print(f"merged {len(args.inputs)} batches ({total_spp} spp), {width}x{height} -> {args.output}")
    if args.stderr:
        print(f"standard error -> {args.stderr}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
