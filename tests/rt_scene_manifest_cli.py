"""Check portable scene dependency manifests and content drift detection."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "rt_scene_manifest.py"


def run(*args):
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)],
                          cwd=ROOT, capture_output=True, text=True)


def main():
    with tempfile.TemporaryDirectory(prefix="rt-scene-manifest-") as temp:
        base = Path(temp)
        root = base / "project"
        sub = root / "sub"
        external = base / "external"
        sub.mkdir(parents=True)
        external.mkdir()
        shared = external / "color.pfm"
        shared.write_bytes(b"PF\n1 1\n-1.0\n" + bytes(12))
        (sub / "mesh.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
        (sub / "materials.rt").write_text(
            "material red diffuse .7 .3 .2\nalbedo-map red ../../external/color.pfm\n", encoding="utf-8")
        (sub / "geometry.rt").write_text("obj red mesh.obj\n", encoding="utf-8")
        scene = root / "main.rt"
        scene.write_text("\n".join((
            "size 8 6",
            "camera 0 0 4 0 0 0 0 1 0 45",
            "include sub/materials.rt",
            "include sub/geometry.rt",
            "albedo-map red ../external/color.pfm",
            "")), encoding="utf-8")
        (root / "unreferenced-output.pfm").write_bytes(b"render output")
        manifest = root / "main.rt.manifest.json"
        created = run(scene)
        assert created.returncode == 0, created.stderr
        data = json.loads(manifest.read_text(encoding="utf-8"))
        assert data["format"] == "rt-scene-dependencies" and data["version"] == 1
        assert data["scene_root"] == "." and data["scene"] == "main.rt"
        paths = [entry["path"] for entry in data["files"]]
        assert paths == sorted(paths) and len(paths) == len(set(paths)) == 5, paths
        assert "../external/color.pfm" in paths
        assert all(not Path(path).is_absolute() for path in paths)
        assert all("unreferenced-output.pfm" not in path for path in paths)
        color = next(entry for entry in data["files"] if entry["path"] == "../external/color.pfm")
        assert color["roles"] == ["albedo_map"]
        assert next(entry for entry in data["files"] if entry["path"] == "main.rt")["roles"] == ["root_scene"]

        second_manifest = root / "copy.manifest.json"
        second = run(scene, "--output", second_manifest)
        assert second.returncode == 0, second.stderr
        assert second_manifest.read_bytes() == manifest.read_bytes(), "manifest must be deterministic"
        verified = run("--verify", manifest)
        assert verified.returncode == 0 and "verified 5 dependency files" in verified.stdout

        moved = base / "moved"
        shutil.copytree(root, moved / "project")
        shutil.copytree(external, moved / "external")
        moved_verify = run("--verify", moved / "project" / manifest.name)
        assert moved_verify.returncode == 0, moved_verify.stderr

        shared.write_bytes(b"PF\n1 1\n-1.0\n" + bytes([1]) * 12)
        drift = run("--verify", manifest)
        assert drift.returncode == 1 and "CHANGED ../external/color.pfm" in drift.stdout
        shared.write_bytes(b"PF\n1 1\n-1.0\n" + bytes(12))
        (sub / "mesh.obj").unlink()
        missing = run("--verify", manifest)
        assert missing.returncode == 1 and "MISSING sub/mesh.obj" in missing.stdout

        missing_scene = root / "missing.rt"
        missing_scene.write_text("size 1 1\ncamera 0 0 1 0 0 0 0 1 0 45\n"
                                 "material base diffuse .5 .5 .5\nnormal-map absent.pfm\n"
                                 "sphere base 0 0 0 1\n", encoding="utf-8")
        absent = run(missing_scene)
        assert absent.returncode == 2 and "scene asset not found" in absent.stderr
        assert not Path(str(missing_scene) + ".manifest.json").exists()

        cycle_a, cycle_b, cycle_root = root / "cycle-a.rt", root / "cycle-b.rt", root / "cycle-root.rt"
        cycle_a.write_text("include cycle-b.rt\n", encoding="utf-8")
        cycle_b.write_text("include cycle-a.rt\n", encoding="utf-8")
        cycle_root.write_text("include cycle-a.rt\n", encoding="utf-8")
        cycle = run(cycle_root)
        assert cycle.returncode == 2 and "cyclic scene include" in cycle.stderr
        assert not Path(str(cycle_root) + ".manifest.json").exists()

        duplicate = dict(data)
        duplicate["files"] = data["files"] + [dict(data["files"][-1])]
        duplicate_path = root / "duplicate.json"
        duplicate_path.write_text(json.dumps(duplicate), encoding="utf-8")
        invalid = run("--verify", duplicate_path)
        assert invalid.returncode == 2 and "duplicate dependency path" in invalid.stderr
    print("rt scene manifest CLI passed: relative snapshot, dedup, relocation, drift, missing, cycle, and output exclusion")


if __name__ == "__main__":
    main()
