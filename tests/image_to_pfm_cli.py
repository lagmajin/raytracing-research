"""Standalone checks for image_to_pfm.py; exits 77 without NumPy/Pillow."""
from pathlib import Path
import subprocess
import sys
import tempfile

try:
    import numpy as np
    from PIL import Image
except ImportError:
    raise SystemExit(77)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "image_to_pfm.py"),
                           *map(str, args)], capture_output=True, text=True)


def read_gray(path):
    with Path(path).open("rb") as stream:
        assert stream.readline().strip() == b"Pf"
        width, height = map(int, stream.readline().split())
        scale = float(stream.readline())
        payload = stream.read()
    values = np.frombuffer(payload, dtype="<f4" if scale < 0 else ">f4")
    assert values.size == width * height
    return values.reshape(height, width)[::-1].astype(np.float64) * abs(scale)


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        rgb = root / "rgb.png"
        image = Image.new("RGB", (1, 2))
        image.putpixel((0, 0), (128, 0, 0))
        image.putpixel((0, 1), (0, 255, 0))
        image.save(rgb)
        linear_out = root / "linear.pfm"
        result = run(rgb, linear_out)
        assert result.returncode == 0, result.stderr
        linear = read_pfm(linear_out)
        assert linear.shape == (2, 1, 3)
        assert abs(linear[0, 0, 0] - 0.2158605) < 1e-6
        np.testing.assert_allclose(linear[1, 0], (0, 1, 0), rtol=0, atol=1e-7)

        direct_out = root / "direct.pfm"
        direct = run(rgb, direct_out, "--source-space", "linear")
        assert direct.returncode == 0, direct.stderr
        assert abs(read_pfm(direct_out)[0, 0, 0] - 128 / 255) < 1e-7

        rgba = root / "rgba.png"
        alpha_image = Image.new("RGBA", (2, 1))
        alpha_image.putpixel((0, 0), (255, 0, 0, 128))
        alpha_image.putpixel((1, 0), (0, 0, 255, 0))
        alpha_image.save(rgba)
        rejected = run(rgba, root / "reject.pfm")
        assert rejected.returncode != 0 and not (root / "reject.pfm").exists()

        ignored_path = root / "ignored.pfm"
        ignored = run(rgba, ignored_path, "--alpha", "ignore")
        assert ignored.returncode == 0, ignored.stderr
        np.testing.assert_allclose(read_pfm(ignored_path)[0],
                                   ((1, 0, 0), (0, 0, 1)), rtol=0, atol=1e-7)

        composite_path = root / "composite.pfm"
        composite = run(rgba, composite_path, "--alpha", "composite",
                        "--background", "0", "0", "1")
        assert composite.returncode == 0, composite.stderr
        expected_alpha = 128 / 255
        np.testing.assert_allclose(read_pfm(composite_path)[0, 0],
                                   (expected_alpha, 0, 1 - expected_alpha),
                                   rtol=0, atol=2e-7)
        np.testing.assert_allclose(read_pfm(composite_path)[0, 1], (0, 0, 1),
                                   rtol=0, atol=1e-7)

        alpha_path = root / "opacity.pfm"
        alpha_result = run(rgba, alpha_path, "--channel", "alpha")
        assert alpha_result.returncode == 0, alpha_result.stderr
        assert alpha_path.read_bytes().startswith(b"Pf\n2 1\n-1.0\n")
        np.testing.assert_allclose(read_gray(alpha_path)[0], (128 / 255, 0), rtol=0, atol=1e-7)

        original_bytes = linear_out.read_bytes()
        overwrite = run(rgb, linear_out)
        assert overwrite.returncode != 0 and linear_out.read_bytes() == original_bytes
        replace = run(rgb, linear_out, "--overwrite", "--source-space", "linear")
        assert replace.returncode == 0, replace.stderr
        assert abs(read_pfm(linear_out)[0, 0, 0] - 128 / 255) < 1e-7
        same_path = run(rgb, rgb, "--overwrite")
        assert same_path.returncode != 0

        broken_output = root / "dangling-output.pfm"
        broken_target = root / "missing-output.pfm"
        try:
            broken_output.symlink_to(broken_target)
        except (OSError, NotImplementedError):
            pass
        else:
            dangling_result = run(rgb, broken_output)
            assert dangling_result.returncode != 0
            assert broken_output.is_symlink() and not broken_target.exists()

        invalid_background = run(rgba, root / "bad.pfm", "--alpha", "composite",
                                 "--background", "0", "2", "0")
        assert invalid_background.returncode != 0 and not (root / "bad.pfm").exists()
        high_bit = root / "sixteen.png"
        Image.fromarray(np.full((1, 1), 32768, dtype=np.uint16)).save(high_bit)
        high_bit_result = run(high_bit, root / "sixteen.pfm")
        assert high_bit_result.returncode != 0 and not (root / "sixteen.pfm").exists()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
