"""Standalone CLI and transform checks for tools/preview.py (CTest skip code 77)."""
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

try:
    import numpy
    from PIL import Image
except ImportError:
    raise SystemExit(77)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import preview


def write_pfm(path, values):
    # PFM stores rows bottom-up; the test image is 1x1.
    path.write_bytes(b"PF\n1 1\n-1.0\n" + struct.pack("<3f", *values))


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "preview.py"),
                           *map(str, args)], capture_output=True, text=True)


class FailingPng:
    def save(self, stream, format):
        assert format == "PNG"
        stream.write(b"partial png")
        raise OSError("simulated interrupted PNG write")


def main():
    # Keep direct checks too, including linear RGB ratio preservation.
    linear = preview.display(numpy.array([[[0.0, 0.0031308, 1.0]]]), 1, "linear")
    assert tuple(linear[0, 0]) == (0, 10, 255)
    old = preview.display(numpy.array([[[1.0, 1.0, 1.0]]]))
    assert tuple(old[0, 0]) == (188, 188, 188)  # old Reinhard behavior
    lum = preview.display(numpy.array([[[1.0, 0.0, 0.0]]]), 1, "reinhard-luminance")
    assert lum[0, 0, 0] == 234 and lum[0, 0, 1] == 0
    assert math.isclose(preview.auto_exposure(numpy.array([[[0.18, 0.18, 0.18]]])), 1.0)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        atomic_target = root / "atomic.png"
        atomic_target.write_bytes(b"previous complete png")
        try:
            preview.save_png_atomic(FailingPng(), atomic_target)
            raise AssertionError("simulated PNG write should fail")
        except OSError as exc:
            assert "simulated" in str(exc)
        assert atomic_target.read_bytes() == b"previous complete png"
        assert not list(root.glob(".preview-*.tmp.png"))
        a, b, out = root / "a.pfm", root / "b.pfm", root / "out.png"
        write_pfm(a, (1, 0.5, 0.25))
        write_pfm(b, (0.5, 0.5, 0.5))
        symlink_target = root / "symlink-target.png"
        symlink_target.write_bytes(b"old png")
        symlink_output = root / "symlink-output.png"
        try:
            symlink_output.symlink_to(symlink_target)
        except (OSError, NotImplementedError):
            pass  # Some Windows configurations do not permit creating symlinks.
        else:
            followed = run(a, "--output", symlink_output, "--tone-map", "linear")
            assert followed.returncode == 0, followed.stderr
            assert symlink_output.is_symlink()
            assert Image.open(symlink_target).getpixel((0, 0)) == (255, 188, 137)
        result = run(a, "--output", out, "--tone-map", "linear", "--exposure-ev", "1")
        assert result.returncode == 0, result.stderr
        assert Image.open(out).size == (1, 1)
        assert Image.open(out).getpixel((0, 0)) == (255, 255, 188)
        # Automatic exposure maps the geometric-mean luminance to 0.18.
        mid = root / "mid.pfm"
        write_pfm(mid, (0.18, 0.18, 0.18))
        result = run(mid, "--output", out, "--auto-exposure", "--tone-map", "linear")
        assert result.returncode == 0, result.stderr
        assert Image.open(out).getpixel((0, 0)) == (118, 118, 118)
        result = run(mid, "--output", out, "--auto-exposure", "--auto-target", "0.36",
                     "--tone-map", "linear")
        assert result.returncode == 0, result.stderr
        assert Image.open(out).getpixel((0, 0)) == (162, 162, 162)
        assert run(mid, "--output", out, "--auto-target", "0.36").returncode != 0
        assert run(mid, "--output", out, "--auto-exposure", "--auto-target", "0").returncode != 0
        # The luminance operator keeps channel ratios, while neutral input maps to ~188.
        red = root / "red.pfm"
        write_pfm(red, (1, 0, 0))
        result = run(red, "--output", out, "--tone-map", "reinhard-luminance")
        assert result.returncode == 0, result.stderr
        assert Image.open(out).getpixel((0, 0)) == (234, 0, 0)
        black = root / "black.pfm"
        write_pfm(black, (0, 0, 0))
        result = run(black, "--output", out, "--auto-exposure", "--tone-map", "reinhard-luminance")
        assert result.returncode == 0, result.stderr
        assert Image.open(out).getpixel((0, 0)) == (0, 0, 0)
        result = run(a, b, "--output", out)
        assert result.returncode == 0, result.stderr
        assert Image.open(out).size == (3, 19)
        comparison = Image.open(out)
        assert comparison.getpixel((0, 18)) == (188, 156, 124)
        assert comparison.getpixel((1, 18)) == (156, 156, 156)
        assert comparison.getpixel((2, 18)) == (255, 0, 255)
        scaled_diff = run(a, b, "--output", out, "--diff-scale", "1e308")
        assert scaled_diff.returncode == 0, scaled_diff.stderr
        assert "RuntimeWarning" not in scaled_diff.stderr
        assert Image.open(out).getpixel((2, 18)) == (255, 0, 255)
        huge = root / "huge.pfm"
        write_pfm(huge, (3e38, 0, 0))
        overflow = run(huge, "--output", out, "--exposure", "1e308")
        assert overflow.returncode != 0
        assert "exposure produced NaN or infinity" in overflow.stderr
        assert "RuntimeWarning" not in overflow.stderr
        # A huge but finite exposure must approach white under Reinhard; a
        # direct 1+x denominator used to overflow and incorrectly map to black.
        bright = root / "bright.pfm"
        write_pfm(bright, (1e-10, 5e-11, 2.5e-11))
        result = run(bright, "--output", out, "--exposure", "1e300", "--tone-map", "reinhard")
        assert result.returncode == 0, result.stderr
        assert Image.open(out).getpixel((0, 0)) == (255, 255, 255)
        result = run(bright, "--output", out, "--exposure", "1e300",
                     "--tone-map", "reinhard-luminance")
        assert result.returncode == 0, result.stderr
        assert Image.open(out).getpixel((0, 0)) == (255, 237, 174)
        linear_large = run(bright, "--output", out, "--exposure", "1e300",
                           "--tone-map", "linear")
        assert linear_large.returncode == 0, linear_large.stderr
        assert "RuntimeWarning" not in linear_large.stderr
        assert Image.open(out).getpixel((0, 0)) == (255, 255, 255)
        assert run(a, "--output", a).returncode != 0
        bad = root / "nan.pfm"
        write_pfm(bad, (float("nan"), 0, 0))
        assert run(bad, "--output", out).returncode != 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
