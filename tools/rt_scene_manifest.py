"""Create or verify a portable, read-only dependency manifest for an .rt scene."""
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile

try:
    from .rt_scene_assets import scene_dependencies, sha256_file
except ImportError:
    from rt_scene_assets import scene_dependencies, sha256_file

FORMAT = "rt-scene-dependencies"
VERSION = 1


def relative_path(path, base):
    try:
        relative = Path(os.path.relpath(path, base)).as_posix()
    except ValueError as exc:
        raise ValueError(f"cannot express dependency relative to scene root: {path}") from exc
    if "\\" in relative or re.match(r"^[A-Za-z]:", relative):
        raise ValueError(f"dependency path is not portable as a relative path: {path}")
    return relative


def is_relative_portable(path):
    return (not Path(path).is_absolute() and not PurePosixPath(path).is_absolute() and
            "\\" not in path and not re.match(r"^[A-Za-z]:", path))


def build_manifest(scene_path, manifest_path):
    scene_path = Path(scene_path).expanduser().resolve()
    manifest_path = Path(manifest_path).expanduser().resolve()
    dependencies = scene_dependencies(scene_path)
    if manifest_path in dependencies:
        raise ValueError("manifest output path is also a scene dependency")
    scene_root = scene_path.parent
    files = []
    for path in sorted(dependencies, key=lambda item: relative_path(item, scene_root)):
        files.append({
            "path": relative_path(path, scene_root),
            "roles": list(dependencies[path]),
            "size_bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        })
    return {
        "format": FORMAT,
        "version": VERSION,
        "scene_root": relative_path(scene_root, manifest_path.parent),
        "scene": relative_path(scene_path, scene_root),
        "files": files,
    }


def write_manifest(path, manifest, overwrite=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    if (path.exists() or path.is_symlink()) and not overwrite:
        raise ValueError(f"refusing to overwrite manifest: {path}")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n",
                                         dir=path.parent, prefix=f".{path.name}.",
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(manifest, stream, indent=2, ensure_ascii=False, sort_keys=True)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load_manifest(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read scene dependency manifest: {exc}") from exc
    if (not isinstance(data, dict) or data.get("format") != FORMAT or
            data.get("version") != VERSION or not isinstance(data.get("files"), list)):
        raise ValueError("unsupported scene dependency manifest")
    if not isinstance(data.get("scene_root"), str) or not isinstance(data.get("scene"), str):
        raise ValueError("manifest scene_root and scene must be relative path strings")
    for value in (data["scene_root"], data["scene"]):
        if "\0" in value or not is_relative_portable(value):
            raise ValueError("manifest paths must be relative and contain no NUL bytes")
    previous = None
    seen = set()
    root_scenes = 0
    for entry in data["files"]:
        if not isinstance(entry, dict):
            raise ValueError("manifest files entries must be objects")
        path = entry.get("path")
        roles = entry.get("roles")
        size = entry.get("size_bytes")
        digest = entry.get("sha256")
        if (not isinstance(path, str) or not path or "\0" in path or
                not is_relative_portable(path) or
                not isinstance(roles, list) or not roles or
                any(not isinstance(role, str) or not role for role in roles) or
                roles != sorted(set(roles)) or type(size) is not int or size < 0 or
                not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("manifest file entry has invalid path, roles, size, or SHA-256")
        if path in seen:
            raise ValueError(f"manifest contains duplicate dependency path: {path}")
        if previous is not None and path < previous:
            raise ValueError("manifest files must be sorted by relative path")
        seen.add(path)
        previous = path
        if "root_scene" in roles:
            root_scenes += 1
            if path != data["scene"]:
                raise ValueError("manifest root_scene role does not match scene path")
    if root_scenes != 1 or data["scene"] not in seen:
        raise ValueError("manifest must declare exactly one root scene file")
    return data


def verify_manifest(path, root_override=None):
    manifest_path = Path(path).expanduser().resolve()
    data = load_manifest(manifest_path)
    root = (Path(root_override).expanduser().resolve() if root_override is not None else
            (manifest_path.parent / Path(data["scene_root"])).resolve())
    changed = []
    resolved_paths = set()
    for entry in data["files"]:
        target = (root / Path(entry["path"])).resolve()
        if target in resolved_paths:
            raise ValueError(f"manifest contains duplicate resolved dependency path: {entry['path']}")
        resolved_paths.add(target)
        if not target.is_file():
            changed.append((entry["path"], "missing"))
            continue
        current_size = target.stat().st_size
        current_hash = sha256_file(target)
        if current_size != entry["size_bytes"] or current_hash != entry["sha256"]:
            changed.append((entry["path"], "changed"))
    if changed:
        for relative, status in changed:
            print(f"{status.upper()} {relative}")
        return 1
    print(f"verified {len(data['files'])} dependency files for {data['scene']}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", nargs="?", type=Path, help="input .rt scene to snapshot")
    parser.add_argument("--output", type=Path, help="manifest path (default: <scene>.manifest.json)")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing manifest")
    parser.add_argument("--verify", type=Path, help="verify files against an existing manifest")
    parser.add_argument("--root", type=Path, help="override the manifest's relative scene root during verification")
    args = parser.parse_args(argv)
    if args.verify is not None:
        if args.scene is not None or args.output is not None or args.overwrite:
            parser.error("--verify cannot be combined with a scene, --output, or --overwrite")
        try:
            return verify_manifest(args.verify, args.root)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    if args.scene is None or args.root is not None:
        parser.error("provide a scene to build a manifest; --root is only valid with --verify")
    scene = args.scene.expanduser().resolve()
    output = args.output.expanduser().resolve() if args.output else scene.with_name(scene.name + ".manifest.json")
    try:
        manifest = build_manifest(scene, output)
        write_manifest(output, manifest, args.overwrite)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"wrote {len(manifest['files'])} dependency files to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
