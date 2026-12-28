"""Check the embedded MLP against NumPy on a four-sample, unfrozen film."""
from pathlib import Path
import re

import numpy as np


def verify(raw, filtered):
    path = Path(__file__).resolve().parents[1] / "include/path_model.inc"
    p = np.array([float(x) for x in re.findall(r"-?\d\.\d+e[+-]\d+", path.read_text())], dtype=np.float32)
    assert p.shape == (147,)
    # The exported expression places output bias first, then one row
    # per hidden unit (three output weights, bias, eight input weights).
    rows = p[3:].reshape(12, 12)
    p = np.concatenate([rows[:, 4:].T.ravel(), rows[:, 3], rows[:, :3].ravel(), p[:3]])
    rgb = np.frombuffer(raw, "<f4").reshape(65, 97, 3)
    # PFM rows run bottom to top. Flipping y only changes the gradient sign.
    encoded = np.log1p(10*rgb)
    padded = np.pad(encoded, ((2, 2), (2, 2), (0, 0)), mode="edge")
    patch = np.lib.stride_tricks.sliding_window_view(padded, (5, 5), axis=(0, 1))
    small = patch[..., 1:4, 1:4]
    y = np.einsum("ijcab,c->ijab", patch, np.array([.2126,.7152,.0722], np.float32))
    local = y[..., 1:4, 1:4]
    axes = (-2, -1)
    center = y[..., 2, 2]
    y3, y5 = local.mean(axes), y.mean(axes)
    pos = np.arange(-2, 3, dtype=np.float32)
    gradient = np.hypot((y*pos).sum(axes), (y*pos[:, None]).sum(axes))/50
    f = np.stack([center, y3, y5, abs(center-y3), abs(y3-y5),
                  local.std(axes), y.std(axes), gradient], axis=-1)
    hidden = np.maximum(0, f @ p[:96].reshape(8, 12)+p[96:108])
    logits = hidden @ p[108:144].reshape(12, 3)+p[144:]
    weights = np.exp(logits-logits.max(-1, keepdims=True))
    weights /= weights.sum(-1, keepdims=True)
    bases = np.stack([encoded, small.mean(axes), patch.mean(axes)], axis=-1)
    expected = np.expm1((bases*weights[..., None, :]).sum(-1))*.1
    measured = np.frombuffer(filtered, "<f4").reshape(expected.shape)
    error = abs(expected-measured)
    print("neural mean/max absolute difference", error.mean(), error.max())
    np.testing.assert_allclose(measured, expected, atol=1e-4, rtol=1e-3)
