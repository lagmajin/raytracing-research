"""Standalone PNG-sequence checks; exits 77 without NumPy or Pillow."""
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
import preview
import sequence_png


class FailingPng:
    def save(self, stream, format):
        assert format == "PNG"
        stream.write(b"partial png")
        raise OSError("simulated interrupted PNG write")


def write_pfm(path, pixels):
    image = np.asarray(pixels, dtype="<f4")
    h, w, channels = image.shape
    assert channels == 3
    path.write_bytes(f"PF\n{w} {h}\n-1.0\n".encode("ascii") + image[::-1].tobytes())


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "sequence_png.py"),
                           *map(str, args)], capture_output=True, text=True)


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        staged_dir = root / "staged-save"
        staged_dir.mkdir()
        staged_path = staged_dir / "frame.png"
        try:
            sequence_png.save_png_new(FailingPng(), staged_path)
            raise AssertionError("simulated PNG write should fail")
        except OSError as exc:
            assert "simulated" in str(exc)
        assert not staged_path.exists()
        assert not list(staged_dir.glob(".sequence-*.tmp.png"))
        staged_path.write_bytes(b"keep")
        try:
            sequence_png.save_png_new(Image.new("RGB", (1, 1)), staged_path)
            raise AssertionError("existing output should not be replaced")
        except FileExistsError:
            pass
        assert staged_path.read_bytes() == b"keep"
        inputs = root / "pfm"
        inputs.mkdir()
        first = np.array([[[1, 0.5, 0.25]]], dtype=np.float32)
        second = np.array([[[0.5, 1, 2]]], dtype=np.float32)
        write_pfm(inputs / "shot_0005.pfm", first)
        write_pfm(inputs / "shot_0006.pfm", second)
        output = root / "png"
        result = run(inputs, "--input-pattern", "shot_{index:04d}.pfm", "--start", 5,
                     "--count", 2, "--output-dir", output, "--exposure-ev", 1,
                     "--tone-map", "reinhard-luminance", "--progress")
        assert result.returncode == 0, result.stderr
        assert "wrote frame 1/2: frame_0005.png" in result.stdout
        assert "wrote frame 2/2: frame_0006.png" in result.stdout
        assert Image.open(output / "frame_0005.png").getpixel((0, 0)) == tuple(
            preview.display(first, 2, "reinhard-luminance")[0, 0])
        assert Image.open(output / "frame_0006.png").getpixel((0, 0)) == tuple(
            preview.display(second, 2, "reinhard-luminance")[0, 0])

        auto_inputs = root / "auto-pfm"
        auto_inputs.mkdir()
        dark = np.full((1, 1, 3), 0.18, dtype=np.float32)
        bright = np.full((1, 1, 3), 0.72, dtype=np.float32)
        write_pfm(auto_inputs / "frame_0000.pfm", dark)
        write_pfm(auto_inputs / "frame_0001.pfm", bright)
        auto_out = root / "auto-png"
        automatic = run(auto_inputs, "--count", 2, "--output-dir", auto_out,
                        "--auto-exposure", "--tone-map", "linear")
        assert automatic.returncode == 0, automatic.stderr
        reported_exposure = float(automatic.stdout.split("exposure=", 1)[1].split(",", 1)[0])
        assert abs(reported_exposure - 0.5) < 1e-6
        assert "tone-map=linear" in automatic.stdout
        # Sequence-wide geometric mean sqrt(.18 * .72) is .36, hence one shared 0.5 multiplier.
        assert Image.open(auto_out / "frame_0000.png").getpixel((0, 0)) == tuple(
            preview.display(dark, 0.5, "linear")[0, 0])
        assert Image.open(auto_out / "frame_0001.png").getpixel((0, 0)) == tuple(
            preview.display(bright, 0.5, "linear")[0, 0])
        custom_out = root / "custom-auto-png"
        custom_auto = run(auto_inputs, "--count", 2, "--output-dir", custom_out,
                          "--auto-exposure", "--auto-target", "0.36", "--tone-map", "linear")
        assert custom_auto.returncode == 0, custom_auto.stderr
        custom_exposure = float(custom_auto.stdout.split("exposure=", 1)[1].split(",", 1)[0])
        assert abs(custom_exposure - 1.0) < 1e-6
        assert Image.open(custom_out / "frame_0000.png").getpixel((0, 0)) == tuple(
            preview.display(dark, 1.0, "linear")[0, 0])
        target_conflict = run(auto_inputs, "--count", 2, "--output-dir", root / "target-conflict",
                              "--auto-target", "0.36")
        target_invalid = run(auto_inputs, "--count", 2, "--output-dir", root / "target-invalid",
                             "--auto-exposure", "--auto-target", "-1")
        assert target_conflict.returncode != 0 and target_invalid.returncode != 0
        conflict = run(auto_inputs, "--count", 2, "--output-dir", root / "conflict",
                       "--auto-exposure", "--exposure", 1)
        assert conflict.returncode != 0
        conflict = run(auto_inputs, "--count", 2, "--output-dir", root / "conflict-ev",
                       "--auto-exposure", "--exposure-ev", 1)
        assert conflict.returncode != 0
        assert not (root / "conflict").exists() and not (root / "conflict-ev").exists()

        black_inputs = root / "black-pfm"
        black_inputs.mkdir()
        write_pfm(black_inputs / "frame_0000.pfm", np.zeros((1, 1, 3), dtype=np.float32))
        write_pfm(black_inputs / "frame_0001.pfm", np.zeros((1, 1, 3), dtype=np.float32))
        black_out = root / "black-png"
        black_result = run(black_inputs, "--count", 2, "--output-dir", black_out,
                           "--auto-exposure", "--tone-map", "linear")
        assert black_result.returncode == 0, black_result.stderr
        assert Image.open(black_out / "frame_0000.png").getpixel((0, 0)) == (0, 0, 0)

        missing_out = root / "missing-out"
        missing = run(inputs, "--input-pattern", "shot_{index:04d}.pfm", "--start", 5,
                      "--count", 3, "--output-dir", missing_out)
        assert missing.returncode != 0
        assert not missing_out.exists()

        mismatch_dir = root / "mismatch"
        mismatch_dir.mkdir()
        write_pfm(mismatch_dir / "frame_0000.pfm", np.zeros((1, 1, 3), dtype=np.float32))
        write_pfm(mismatch_dir / "frame_0001.pfm", np.zeros((2, 1, 3), dtype=np.float32))
        mismatch_out = root / "mismatch-out"
        mismatch = run(mismatch_dir, "--count", 2, "--output-dir", mismatch_out)
        assert mismatch.returncode != 0
        assert not mismatch_out.exists()

        occupied = root / "occupied"
        occupied.mkdir()
        keep = occupied / "frame_0006.png"
        keep.write_bytes(b"keep")
        overwrite = run(inputs, "--input-pattern", "shot_{index:04d}.pfm", "--start", 5,
                        "--count", 2, "--output-dir", occupied)
        assert overwrite.returncode != 0
        assert not (occupied / "frame_0005.png").exists()
        assert keep.read_bytes() == b"keep"

        dangling = root / "dangling-output"
        dangling.mkdir()
        dangling_path = dangling / "frame_0006.png"
        try:
            dangling_path.symlink_to(dangling / "missing-target.png")
        except (OSError, NotImplementedError):
            pass  # Some Windows configurations do not permit creating symlinks.
        else:
            dangling_result = run(inputs, "--input-pattern", "shot_{index:04d}.pfm",
                                  "--start", 5, "--count", 2, "--output-dir", dangling)
            assert dangling_result.returncode != 0
            assert not (dangling / "frame_0005.png").exists()
            assert dangling_path.is_symlink()

        dangling_dir = root / "dangling-dir"
        missing_dir_target = root / "not-created"
        try:
            dangling_dir.symlink_to(missing_dir_target, target_is_directory=True)
        except (OSError, NotImplementedError):
            pass
        else:
            dangling_dir_result = run(inputs, "--input-pattern", "shot_{index:04d}.pfm",
                                      "--start", 5, "--count", 2, "--output-dir", dangling_dir)
            assert dangling_dir_result.returncode != 0
            assert dangling_dir.is_symlink() and not missing_dir_target.exists()

        dangling_parent = root / "dangling-parent"
        nested_target = root / "nested-not-created"
        try:
            dangling_parent.symlink_to(nested_target, target_is_directory=True)
        except (OSError, NotImplementedError):
            pass
        else:
            nested_output = dangling_parent / "child"
            nested_result = run(inputs, "--input-pattern", "shot_{index:04d}.pfm",
                                "--start", 5, "--count", 2, "--output-dir", nested_output)
            assert nested_result.returncode != 0
            assert dangling_parent.is_symlink() and not nested_target.exists()

        blocked = root / "blocked"
        blocked.mkdir()
        blocker = blocked / "frame_0006"
        blocker.write_text("preserve", encoding="ascii")
        nested = run(inputs, "--input-pattern", "shot_{index:04d}.pfm", "--start", 5,
                     "--count", 2, "--output-dir", blocked,
                     "--output-pattern", "frame_{index:04d}/image.png")
        assert nested.returncode != 0
        assert not (blocked / "frame_0005").exists()
        assert blocker.read_text(encoding="ascii") == "preserve"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
