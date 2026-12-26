"""Standalone CLI checks for tools/merge_films.py; NumPy is optional (skip 77)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

try:
    import numpy as np
except ImportError:
    raise SystemExit(77)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm


def write_pfm(path, image):
    image = np.asarray(image, dtype="<f4")
    h, w, c = image.shape
    assert c == 3
    path.write_bytes(f"PF\n{w} {h}\n-1.0\n".encode("ascii") + image[::-1].tobytes())


def sidecar(path, value):
    Path(str(path) + ".json").write_text(json.dumps(value), encoding="utf-8")


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "merge_films.py"),
                           *map(str, args)], capture_output=True, text=True)


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        a, b = root / "a.pfm", root / "b.pfm"
        write_pfm(a, np.ones((1, 2, 3), dtype=np.float32))
        write_pfm(b, np.full((1, 2, 3), 3, dtype=np.float32))
        common = {"width": 2, "height": 1}
        sidecar(a, {**common, "spp": 2, "seed": 101})
        sidecar(b, {**common, "spp": 4, "seed": 202})
        output, stderr = root / "mean.pfm", root / "stderr.pfm"
        result = run(a, b, "--output", output, "--stderr", stderr)
        assert result.returncode == 0, result.stderr
        expected_mean = 14 / 6
        expected_stderr = np.sqrt((2*(1-expected_mean)**2 + 4*(3-expected_mean)**2) / 6)
        np.testing.assert_allclose(read_pfm(output), expected_mean, rtol=1e-6, atol=1e-6)
        np.testing.assert_allclose(read_pfm(stderr), expected_stderr, rtol=1e-6, atol=1e-6)

        explicit = root / "explicit.pfm"
        result = run(a, b, "--spp", "2", "4", "--output", explicit)
        assert result.returncode == 0, result.stderr
        np.testing.assert_allclose(read_pfm(explicit), read_pfm(output), rtol=0, atol=0)
        assert run(a, a, "--spp", "2", "2", "--output", root / "duplicate.pfm").returncode != 0
        assert run(a, b, "--output", a).returncode != 0
        assert run(a, b, "--output", output, "--stderr", output).returncode != 0

        mismatch = root / "mismatch.pfm"
        write_pfm(mismatch, np.zeros((2, 2, 3), dtype=np.float32))
        sidecar(mismatch, {"width": 2, "height": 2, "spp": 1, "seed": 303})
        assert run(a, mismatch, "--output", root / "dimensions.pfm").returncode != 0
        corrupt = root / "corrupt.pfm"
        corrupt.write_bytes(b"PF\n2 1\n-1\nshort")
        sidecar(corrupt, {**common, "spp": 1, "seed": 404})
        assert run(a, corrupt, "--output", root / "corrupt-output.pfm").returncode != 0

        repeated_seed = root / "same-seed.pfm"
        write_pfm(repeated_seed, np.full((1, 2, 3), 2, dtype=np.float32))
        sidecar(repeated_seed, {**common, "spp": 3, "seed": 101})
        assert run(a, repeated_seed, "--output", root / "not-independent.pfm").returncode != 0
        assert run(a, repeated_seed, "--spp", "2", "3", "--output",
                   root / "not-independent-explicit.pfm").returncode != 0

        dxr_style = root / "dxr-style.pfm"
        write_pfm(dxr_style, np.full((1, 2, 3), 2, dtype=np.float32))
        sidecar(dxr_style, {"spp": 3, "seed": 404, "variable_spp": False})
        assert run(a, dxr_style, "--output", root / "dxr-style-merged.pfm").returncode == 0

        variable = root / "variable.pfm"
        write_pfm(variable, np.full((1, 2, 3), 2, dtype=np.float32))
        sidecar(variable, {**common, "spp": 4, "seed": 303, "variable_spp": True})
        assert run(a, variable, "--spp", "2", "4", "--output",
                   root / "variable-weight.pfm").returncode != 0

        malformed = root / "malformed-metadata.pfm"
        write_pfm(malformed, np.full((1, 2, 3), 2, dtype=np.float32))
        sidecar(malformed, {**common, "spp": 1.5, "seed": 505})
        assert run(a, malformed, "--output", root / "fractional-spp.pfm").returncode != 0
        sidecar(malformed, {**common, "spp": True, "seed": 505})
        assert run(a, malformed, "--output", root / "boolean-spp.pfm").returncode != 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
