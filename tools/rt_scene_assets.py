"""Resolve the recursive scene and external-file inputs used by .rt scenes."""
import hashlib
from pathlib import Path

MAX_SCENE_INCLUDE_FILES = 64


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def scene_commands(scene_path):
    """Yield recursively expanded commands, sharing material names in source order."""
    material_names = set()
    active = []

    def visit(path):
        path = Path(path).resolve()
        if path in active:
            chain = " -> ".join(str(item) for item in (*active, path))
            raise ValueError(f"cyclic scene include: {chain}")
        if len(active) >= MAX_SCENE_INCLUDE_FILES:
            raise ValueError(f"scene include depth exceeds {MAX_SCENE_INCLUDE_FILES} open files")
        if not path.is_file():
            raise ValueError(f"scene include not found: {path}")
        active.append(path)
        try:
            yield path, 0, None, material_names
            for line_number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
                fields = line.split("#", 1)[0].split()
                if not fields:
                    continue
                if fields[0] == "include":
                    if len(fields) != 2:
                        raise ValueError(f"{path}:{line_number}: include requires one path")
                    child = Path(fields[1])
                    if not child.is_absolute():
                        child = path.parent / child
                    yield from visit(child)
                else:
                    yield path, line_number, fields, material_names
                    if fields[0] == "material" and len(fields) >= 2:
                        material_names.add(fields[1])
        finally:
            active.pop()

    yield from visit(scene_path)


def scene_dependencies(scene_path):
    """Return resolved dependency paths mapped to sorted roles, deduplicated by path."""
    scene_path = Path(scene_path).resolve()
    dependencies = {}

    def add(path, role):
        path = Path(path).resolve()
        dependencies.setdefault(path, set()).add(role)

    for current_scene, _line_number, fields, material_names in scene_commands(scene_path):
        add(current_scene, "root_scene" if current_scene == scene_path else "included_scene")
        if fields is None:
            continue
        op = fields[0]
        asset = None
        if op == "material" and len(fields) >= 4:
            material_names.add(fields[1])
            if fields[2] == "materialx":
                asset, role = fields[3], "materialx"
            else:
                continue
        elif op in ("obj", "photometry") and len(fields) >= 3:
            asset = fields[2]
            role = "obj" if op == "obj" else "photometry"
        elif op in ("normal-map", "opacity-map", "envmap") and len(fields) >= 2:
            asset = fields[1]
            role = {"normal-map": "normal_map", "opacity-map": "opacity_map",
                    "envmap": "environment_map"}[op]
        elif op == "albedo-map" and len(fields) >= 2:
            if fields[1] in material_names and len(fields) >= 3:
                asset = fields[2]
            else:
                asset = fields[1]
            role = "albedo_map"
        else:
            continue
        path = Path(asset)
        if not path.is_absolute():
            path = current_scene.parent / path
        path = path.resolve()
        if not path.is_file():
            raise ValueError(f"scene asset not found: {path}")
        add(path, role)
    return {path: tuple(sorted(roles)) for path, roles in dependencies.items()}


def referenced_assets(scene_path):
    """Return resolved dependency paths and hashes, as used by progressive resume."""
    return {str(path): sha256_file(path)
            for path in sorted(scene_dependencies(scene_path), key=str)}
