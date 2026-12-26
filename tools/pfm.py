"""Read the renderer's three-channel PFM format, in top-down image order."""
import math
from pathlib import Path

import numpy as np


def read_pfm(path, *, dtype=np.float64):
    """Return finite linear RGB. Scale magnitude is applied before narrowing."""
    with Path(path).open("rb") as stream:
        if stream.readline().strip() != b"PF":
            raise ValueError(f"{path}: expected RGB PFM (PF)")
        try:
            width, height = map(int, stream.readline().split())
            scale = float(stream.readline())
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"{path}: invalid PFM header") from exc
        if width <= 0 or height <= 0 or not math.isfinite(scale) or scale == 0:
            raise ValueError(f"{path}: invalid PFM dimensions or scale")
        payload = stream.read()
    expected = width * height * 3 * 4
    if len(payload) != expected:
        raise ValueError(f"{path}: expected {expected} pixel bytes, got {len(payload)}")
    data = np.frombuffer(payload, dtype="<f4" if scale < 0 else ">f4").reshape(height, width, 3)[::-1]
    with np.errstate(over="ignore", invalid="ignore"):
        if abs(scale) != 1:
            data = data.astype(np.float64) * abs(scale)
        data = np.ascontiguousarray(data, dtype=dtype)
    if not np.isfinite(data).all():
        raise ValueError(f"{path}: non-finite or out-of-range PFM values for {np.dtype(dtype)}")
    return data
