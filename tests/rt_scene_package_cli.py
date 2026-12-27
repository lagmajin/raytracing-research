"""Package a scene, relocate it, and compare CPU render inputs and output."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools" / "rt_scene_manifest.py"
PACKAGE = ROOT / "tools" / "package_rt_scene.py"


def invoke(script, *args):
    return subprocess.run([sys.executable, str(script), *map(str, args)], cwd=ROOT,
                          capture_output=True, text=True)


def render(exe, scene, output):
    return subprocess.run([str(exe), str(scene), str(output), "2", "8017", "1", "--single8"],
                          cwd=ROOT, capture_output=True, text=True)


def main():
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="rt-scene-package-") as temp:
        base = Path(temp)
        project = base / "project"
        scenes = project / "scenes"
        shared = project / "shared"
        assets = base / "shared-assets"
        scenes.mkdir(parents=True)
        shared.mkdir()
        assets.mkdir()
        (assets / "albedo.pfm").write_bytes(b"PF\n1 1\n-1.0\n" + bytes((90, 170, 220)) + bytes(9))
        (shared / "surface.rt").write_text(
            "material red diffuse .7 .5 .4\nalbedo-map red ../../shared-assets/albedo.pfm\n",
            encoding="utf-8")
        (scenes / "geometry.rt").write_text("sphere red 0 0 0 .7\n", encoding="utf-8")
        scene = scenes / "main.rt"
        scene.write_text("size 12 8\ncamera 0 0 3 0 0 0 0 1 0 45\n"
                         "include ../shared/surface.rt\ninclude geometry.rt\n", encoding="utf-8")
        manifest = scenes / "main.rt.manifest.json"
        created = invoke(MANIFEST, scene)
        assert created.returncode == 0, created.stderr

        bundle = base / "portable-bundle"
        packaged = invoke(PACKAGE, manifest, bundle)
        assert packaged.returncode == 0, packaged.stderr
        verify = invoke(PACKAGE, "--verify", bundle)
        assert verify.returncode == 0, verify.stderr
        bundled_manifest = json.loads((bundle / "scene-dependencies.json").read_text(encoding="utf-8"))
        assert bundled_manifest["files"] == json.loads(manifest.read_text(encoding="utf-8"))["files"]
        bundled_scene = bundle / bundled_manifest["scene_root"] / bundled_manifest["scene"]

        original_output, bundled_output = base / "original.pfm", base / "bundled.pfm"
        for input_scene, output in ((scene, original_output), (bundled_scene, bundled_output)):
            result = render(exe, input_scene, output)
            assert result.returncode == 0, result.stderr
        assert original_output.read_bytes() == bundled_output.read_bytes(), "relocated bundle changed CPU output"

        assert invoke(PACKAGE, manifest, bundle).returncode != 0, "must reject destination overwrite"
        drift_source = base / "drift-project"
        shutil.copytree(bundle, drift_source)
        changed_asset = drift_source / "inputs" / "shared-assets" / "albedo.pfm"
        changed_asset.write_bytes(changed_asset.read_bytes() + b"x")
        drift = invoke(PACKAGE, "--verify", drift_source)
        assert drift.returncode == 1 and "CHANGED ../../shared-assets/albedo.pfm" in drift.stdout, (drift.returncode, drift.stdout, drift.stderr)
    print("rt scene package CLI passed: relocation, hash preservation, CPU render parity, overwrite and drift checks")


if __name__ == "__main__":
    main()
