"""Verify Vulkan Light Mix against fresh renders with the same two occluding emitters."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm


def run(tool, *args, error=None):
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / tool), *map(str, args)],
                          text=True, capture_output=True, cwd=ROOT)
    if error:
        assert proc.returncode and error in proc.stderr, proc.stderr
    elif proc.returncode:
        raise RuntimeError(proc.stdout + proc.stderr)


def check(directory, build):
    source = ROOT / "tests/data"
    for asset in ["hybrid_attribute_triangle.obj", "hybrid_attribute_albedo.pfm"]:
        shutil.copy2(source / asset, directory)
    first = (source / "hybrid_attribute_triangle.rt").read_text()
    second = (source / "hybrid_attribute_multilight.rt").read_text().splitlines()[-1]
    scene = directory / "input.rt"
    mix = directory / "mix"
    original = directory / "original.pfm"

    def render(rgb, output, *options, error=None):
        scene.write_text(first + "\nmaterial fill light " + rgb + "\n"
                         + second.replace("quad lamp ", "quad fill ") + "\n")
        run("hybrid_preview.py", scene, "--build-dir", build, "--output", directory / "preview.png",
            "--pfm-output", output, *options, error=error)

    render("12 0 12", original, "--light-mix-dir", mix)
    manifest = json.loads((mix / "manifest.json").read_text())
    assert [light["primitive"] for light in manifest["lights"]] == [2, 3]
    assert np.array_equal(read_pfm(original), read_pfm(mix / "beauty.pfm"))
    render("12 0 12", original, "--light-mix-dir", mix, error="new directory")
    render("12 0 12", original, "--light-mix-dir", directory / "invalid", "--backend", "cpu",
           error="requires Vulkan")
    for name, rgb, config in [
        ("identity", "12 0 12", {}),
        ("mute", "0 0 0", {"mute_lights": [1]}),
        ("color", "6 8 18", {"light_overrides": {"1": [6, 8, 18]}}),
    ]:
        settings = directory / "config.json"
        settings.write_text(json.dumps(config))
        output = directory / f"{name}.pfm"
        run("light_mix_compose.py", mix, output, "--config", settings, "--stream")
        reference = directory / "reference.pfm"
        render(rgb, reference)
        if name == "identity":
            assert np.array_equal(read_pfm(original), read_pfm(reference))
        else:
            assert np.max(np.abs(read_pfm(reference) - read_pfm(original))) > 0.1
        delta = np.max(np.abs(read_pfm(reference) - read_pfm(output)))
        print(f"{name} max_abs={delta:.9g}")
        assert delta < 5e-6


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp), parser.parse_args().build_dir.resolve())
