"""Copy an .rt scene and its declared inputs into a self-contained directory."""
import argparse
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile

try:
    from .rt_scene_manifest import load_manifest, verify_manifest, write_manifest
except ImportError:
    from rt_scene_manifest import load_manifest, verify_manifest, write_manifest

BUNDLE_MANIFEST = "scene-dependencies.json"


def package_scene(manifest_path, destination):
    manifest_path = Path(manifest_path).expanduser().resolve()
    requested_destination = Path(destination).expanduser().absolute()
    if requested_destination.exists() or requested_destination.is_symlink():
        raise ValueError(f"refusing to overwrite existing package destination: {requested_destination}")
    destination = requested_destination.resolve()
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"refusing to overwrite existing package destination: {destination}")
    data = load_manifest(manifest_path)
    if verify_manifest(manifest_path) != 0:
        raise ValueError("source dependencies differ from their manifest; refresh the manifest before packaging")
    source_root = (manifest_path.parent / Path(data["scene_root"])).resolve()
    source_scene = (source_root / Path(data["scene"])).resolve()
    sources = [(source_root / Path(entry["path"])).resolve() for entry in data["files"]]
    try:
        anchor = Path(os.path.commonpath([str(source_root), *(str(path) for path in sources)])).resolve()
    except ValueError as exc:
        raise ValueError(f"dependencies span roots that cannot share a portable package: {exc}") from exc
    try:
        root_relative = source_root.relative_to(anchor)
        scene_relative = source_scene.relative_to(anchor)
        package_relative = [path.relative_to(anchor) for path in sources]
    except ValueError as exc:
        raise ValueError(f"dependency escapes the common package root: {exc}") from exc
    planned = []
    normalized = set()
    for source, relative in zip(sources, package_relative):
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"dependency escapes the package root: {source}")
        portable = relative.as_posix()
        package_path = PurePosixPath("inputs") / PurePosixPath(portable)
        collision_key = package_path.as_posix().casefold()
        if collision_key in normalized:
            raise ValueError(f"case-insensitive package path collision: {package_path}")
        normalized.add(collision_key)
        planned.append((source, package_path))
    for key in normalized:
        parts = key.split("/")
        for index in range(1, len(parts)):
            if "/".join(parts[:index]) in normalized:
                raise ValueError(f"package file/directory path collision: {key}")

    packaged_manifest = {
        "format": data["format"],
        "version": data["version"],
        "scene_root": (PurePosixPath("inputs") / PurePosixPath(root_relative.as_posix())).as_posix(),
        "scene": data["scene"],
        "files": data["files"],
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{destination.name}.", dir=destination.parent))
    try:
        staging_inputs = (staging / "inputs").resolve()
        for source, package_path in planned:
            target = staging / Path(package_path.as_posix())
            target_resolved = target.resolve()
            try:
                target_resolved.relative_to(staging_inputs)
            except ValueError as exc:
                raise ValueError(f"package target escapes staging directory: {package_path}") from exc
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        bundle_manifest_path = staging / BUNDLE_MANIFEST
        write_manifest(bundle_manifest_path, packaged_manifest)
        if verify_manifest(bundle_manifest_path) != 0:
            raise ValueError("copied package does not match its dependency manifest")
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"package destination appeared during copy: {destination}")
        os.replace(staging, destination)
        staging = None
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging)
    print(f"packaged {len(planned)} dependency files; scene: "
          f"{(destination / Path(packaged_manifest['scene_root']) / Path(packaged_manifest['scene']))}")
    return destination


def verify_bundle(destination):
    destination = Path(destination).expanduser().resolve()
    manifest_path = destination / BUNDLE_MANIFEST
    if not manifest_path.is_file():
        raise ValueError(f"bundle manifest not found: {manifest_path}")
    return verify_manifest(manifest_path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", nargs="?", type=Path, help="source dependency manifest")
    parser.add_argument("destination", nargs="?", type=Path, help="new package directory")
    parser.add_argument("--verify", type=Path, help="verify an existing package directory")
    args = parser.parse_args(argv)
    try:
        if args.verify is not None:
            if args.manifest is not None or args.destination is not None:
                parser.error("--verify cannot be combined with positional paths")
            return verify_bundle(args.verify)
        if args.manifest is None or args.destination is None:
            parser.error("provide a source manifest and a new package directory")
        package_scene(args.manifest, args.destination)
        return 0
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
