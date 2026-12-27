"""Queue resume rejects changes to recursively referenced scenes and assets."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
QUEUE = ROOT / "tools" / "render_queue.py"


def run(*args):
    return subprocess.run([sys.executable, str(QUEUE), *map(str, args)], cwd=ROOT,
                          capture_output=True, text=True)


def main():
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="render-queue-assets-") as temp:
        base = Path(temp)
        project = base / "project"
        scenes = project / "scenes"
        shared = project / "shared"
        external = base / "external"
        for path in (scenes, shared, external):
            path.mkdir(parents=True)
        asset = external / "albedo.pfm"
        original_asset = b"PF\n1 1\n-1.0\n" + bytes((180, 100, 70)) + bytes(9)
        asset.write_bytes(original_asset)
        asset_link = project / "asset-link.pfm"
        symlink_used = False
        try:
            os.symlink(asset, asset_link)
            symlink_used = True
        except OSError:
            pass
        asset_ref = "../asset-link.pfm" if symlink_used else "../../external/albedo.pfm"
        included = shared / "materials.rt"
        included.write_text(f"material red diffuse .7 .5 .4\nalbedo-map red {asset_ref}\n", encoding="utf-8")
        scene = scenes / "main.rt"
        scene.write_text("size 8 6\ncamera 0 0 3 0 0 0 0 1 0 45\n"
                         "include ../shared/materials.rt\nsphere red 0 0 0 .7\n", encoding="utf-8")
        output = base / "render.pfm"
        manifest = base / "jobs.json"
        report = base / "report.json"
        job = {"id": "nested-assets", "backend": "cpu", "scene": str(scene),
               "output": str(output), "spp": 1, "seed": 91, "depth": 2}
        manifest.write_text(json.dumps({"version": 1, "jobs": [job]}), encoding="utf-8")
        first = run(manifest, "--report", report, "--cpu-exe", exe, "--dxr-exe", exe)
        assert first.returncode == 0, (first.stdout, first.stderr)
        record = json.loads(report.read_text(encoding="utf-8"))["jobs"][0]
        assert len(record["scene_inputs_sha256"]) == 64

        asset.write_bytes(original_asset + b"changed")
        changed_asset = run(manifest, "--report", report, "--resume", "--cpu-exe", exe, "--dxr-exe", exe)
        assert changed_asset.returncode == 2 and "configuration differs" in changed_asset.stderr
        asset.write_bytes(original_asset)
        included.write_text(included.read_text(encoding="utf-8") + "# changed include\n", encoding="utf-8")
        changed_include = run(manifest, "--report", report, "--resume", "--cpu-exe", exe, "--dxr-exe", exe)
        assert changed_include.returncode == 2 and "configuration differs" in changed_include.stderr

        collision_manifest = base / "collision.json"
        collision_output = base / "never-created.pfm"
        collision_job = dict(job, output=str(collision_output))
        second = dict(collision_job, id="duplicate-output")
        collision_manifest.write_text(json.dumps({"version": 1, "jobs": [collision_job, second]}), encoding="utf-8")
        collision = run(collision_manifest, "--report", base / "collision-report.json",
                        "--cpu-exe", exe, "--dxr-exe", exe, "--dry-run")
        assert collision.returncode == 2 and "output path collision" in collision.stderr
    print("render queue recursive resume CLI passed: include/asset drift, external/symlink input, output collision")


if __name__ == "__main__":
    main()
