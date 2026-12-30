#!/usr/bin/env python3
"""Statically diagnose renderer .rt scenes without modifying them."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import sys


MAX_INCLUDE_FILES = 64


@dataclass(frozen=True)
class Diagnostic:
    severity: str
    code: str
    line: int
    message: str
    reference: str = ""
    file: str = ""


def _finite(values):
    try:
        result = [float(value) for value in values]
    except ValueError:
        return None
    return result if all(math.isfinite(value) for value in result) else None


def check_scene(scene_path):
    scene_path = Path(scene_path).expanduser().resolve()
    root_dir = scene_path.parent
    diagnostics = []
    material_names = set()
    material_kinds = {}
    current_object = ''
    object_names = set()
    light_objects = set()
    pending_links = []
    object_sets = {}
    object_set_prefixes = {}
    saw_size = saw_camera = saw_geometry = False

    def add(severity, code, file_path, line, message, reference=""):
        diagnostics.append(Diagnostic(severity, code, line, message, reference, str(file_path)))

    def resolved(token, base_dir):
        path = Path(token).expanduser()
        return (path if path.is_absolute() else base_dir / path).resolve()

    def is_external(path):
        try:
            path.relative_to(root_dir)
            return False
        except ValueError:
            return True

    def asset(token, file_path, line, role):
        path = resolved(token, file_path.parent)
        if is_external(path):
            add("warning", "external_asset", file_path, line,
                f"{role} resolves outside the root scene directory", token)
        if not path.is_file():
            add("error", "missing_asset", file_path, line, f"{role} file does not exist", token)

    def expanded_lines(file_path, depth, active, included_from=None):
        file_path = file_path.resolve()
        if depth > MAX_INCLUDE_FILES:
            parent, parent_line = included_from
            add("error", "include_depth", parent, parent_line,
                f"include chain exceeds {MAX_INCLUDE_FILES} simultaneously open files, including the root",
                str(file_path))
            return
        if file_path in active:
            parent, parent_line = included_from
            add("error", "include_cycle", parent, parent_line,
                f"include cycle reaches {file_path}", str(file_path))
            return
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            if included_from is None:
                add("error", "scene_read", file_path, 0, str(exc))
            else:
                parent, parent_line = included_from
                add("error", "include_read", parent, parent_line,
                    f"cannot read included file {file_path}: {exc}", str(file_path))
            return

        active.add(file_path)
        try:
            for line, raw in enumerate(text.splitlines(), 1):
                # Match the renderer's whitespace-tokenized syntax and '#' comments.
                tokens = raw.split("#", 1)[0].split()
                if not tokens:
                    continue
                if tokens[0] == "include":
                    if len(tokens) != 2:
                        add("error", "invalid_row", file_path, line,
                            f"include expects one path, found {len(tokens) - 1} argument(s)")
                        continue
                    child = resolved(tokens[1], file_path.parent)
                    if is_external(child):
                        add("warning", "external_asset", file_path, line,
                            "included scene resolves outside the root scene directory", tokens[1])
                    yield from expanded_lines(child, depth + 1, active, (file_path, line))
                else:
                    yield file_path, line, tokens
        finally:
            active.remove(file_path)

    def require_material(name, file_path, line):
        if name not in material_names:
            add("error", "unresolved_material", file_path, line,
                f"material {name!r} has not been defined before this reference", name)

    for file_path, line, tokens in expanded_lines(scene_path, 1, set()):
        nonlocal_values = None  # Keep command handlers local and explicit.
        op, args = tokens[0], tokens[1:]

        def exact(count):
            if len(args) != count:
                add("error", "invalid_row", file_path, line,
                    f"{op} expects {count} argument(s), found {len(args)}")
                return False
            return True

        def numbers(values, label):
            parsed = _finite(values)
            if parsed is None:
                add("error", "invalid_number", file_path, line, f"{label} must contain finite numbers")
            return parsed

        if op == "object":
            if exact(1): current_object=args[0]
        elif op == "object-set":
            if len(args) < 2 or args[0].startswith('@'):
                add("error", "invalid_object_set", file_path, line,
                    "object-set requires a name without @ prefix and at least one object")
            elif args[0] in object_sets:
                add("error", "duplicate_object_set", file_path, line, f"duplicate object-set {args[0]!r}", args[0])
            elif len(set(args[1:])) != len(args[1:]):
                add("error", "duplicate_object_set_member", file_path, line,
                    f"duplicate member of object-set {args[0]!r}", args[0])
            else:
                object_sets[args[0]] = (file_path,line,args[1:])
        elif op == "object-set-prefix":
            if exact(2):
                if args[0].startswith('@'):
                    add("error", "invalid_object_set", file_path, line, "object-set-prefix requires a name without @ prefix")
                elif args[0] in object_sets:
                    add("error", "duplicate_object_set", file_path, line, f"duplicate object-set {args[0]!r}", args[0])
                else:
                    object_sets[args[0]] = (file_path,line,[])
                    object_set_prefixes[args[0]] = args[1]
        elif op in ("light-link", "shadow-link"):
            if exact(3):
                if args[1] not in ("include", "exclude"):
                    add("error", "invalid_link", file_path, line, "link mode must be include or exclude")
                else: pending_links.append((file_path,line,args[0],args[2]))
        elif op == "size":
            if exact(2):
                try:
                    width, height = (int(value, 10) for value in args)
                    if width <= 0 or height <= 0 or width > 16384 or height > 16384:
                        raise ValueError
                    saw_size = True
                except ValueError:
                    add("error", "invalid_size", file_path, line, "size must contain integers in [1, 16384]")
        elif op == "camera":
            if exact(10):
                values = numbers(args, "camera")
                if values is not None:
                    eye, target, up = values[:3], values[3:6], values[6:9]
                    direction = [target[i] - eye[i] for i in range(3)]
                    cross = (direction[1] * up[2] - direction[2] * up[1],
                             direction[2] * up[0] - direction[0] * up[2],
                             direction[0] * up[1] - direction[1] * up[0])
                    if not 0 < values[9] < 179 or sum(v * v for v in direction) == 0 or sum(v * v for v in cross) == 0:
                        add("error", "invalid_camera", file_path, line,
                            "camera needs distinct eye/target, nonparallel up, and FOV in (0,179)")
                    else:
                        saw_camera = True
        elif op in ("focus", "aperture"):
            if exact(1):
                values = numbers(args, op)
                if values is not None and values[0] < 0:
                    add("error", "invalid_number", file_path, line, f"{op} must be nonnegative")
        elif op == "medium":
            if exact(9):
                values = numbers(args, op)
                if values is not None and (values[0] < 0 or values[1] < 0 or abs(values[2]) >= 1 or
                                           any(values[i] >= values[i + 3] for i in range(3, 6))):
                    add("error", "invalid_medium", file_path, line, "invalid medium coefficients or bounds")
        elif op == "material":
            if len(args) < 2:
                add("error", "invalid_row", file_path, line, "material needs a name and kind")
                continue
            name, token = args[:2]
            if name in material_names:
                add("error", "duplicate_material", file_path, line, f"material {name!r} is already defined", name)
                continue
            if token == "materialx":
                if len(args) != 4:
                    add("error", "invalid_row", file_path, line,
                        "material materialx expects name, document path, and node name")
                    continue
                asset(args[2], file_path, line, "MaterialX document")
                material_names.add(name)
                material_kinds[name] = "materialx"
                continue
            kind, separator, proposal = token.partition(":")
            if separator and (not kind.startswith("ggx") or proposal not in ("v", "mix", "pick", "lit")):
                add("error", "invalid_material", file_path, line, f"unsupported material proposal {proposal!r}")
                continue
            if kind not in ("diffuse", "ggx1", "ggx", "ggxms", "ggxauto", "openpbr_metal", "varnish", "fabric", "mirror", "glass", "light"):
                add("error", "invalid_material", file_path, line, f"unknown material kind {kind!r}")
                continue
            count = 3 + int(kind in ("ggx", "ggxms", "ggxauto", "openpbr_metal", "varnish", "fabric")) + int(kind == "glass")
            if len(args) != 2 + count:
                add("error", "invalid_row", file_path, line, f"material {kind} expects {count} numeric parameter(s)")
                continue
            values = numbers(args[2:], f"material {kind}")
            if values is not None:
                if min(values[:3]) < 0 or (kind != "light" and max(values[:3]) > 1):
                    add("error", "invalid_material", file_path, line, "material color is outside supported range")
                if kind in ("ggx", "ggxms", "ggxauto", "openpbr_metal", "varnish", "fabric") and not .125 <= values[3] <= 1:
                    add("error", "invalid_material", file_path, line, "GGX alpha must be in [.125,1]")
                if kind == "glass" and values[3] <= 1:
                    add("error", "invalid_material", file_path, line, "glass IOR must be greater than 1")
            material_names.add(name)
            material_kinds[name] = kind
        elif op == "photometry":
            if exact(2):
                require_material(args[0], file_path, line)
                asset(args[1], file_path, line, "photometry profile")
        elif op == "uv-transform":
            if exact(5):
                require_material(args[0], file_path, line)
                values = numbers(args[1:], op)
                if values is not None and (values[0] == 0 or values[1] == 0):
                    add("error", "invalid_uv_transform", file_path, line, "UV scale must be nonzero")
        elif op in ("sphere", "quad", "triangle", "box", "cylinder"):
            counts = {"sphere": 5, "quad": 10, "triangle": 10, "box": 7, "cylinder": 7}
            if exact(counts[op]):
                require_material(args[0], file_path, line)
                numeric = args[1:]
                if op == "cylinder":
                    values = numbers(numeric[:5], op)
                    try:
                        segments = int(numeric[5], 10)
                    except ValueError:
                        segments = 0
                    if values is not None and (values[3] <= 0 or values[4] <= 0 or segments < 3):
                        add("error", "invalid_geometry", file_path, line, "invalid cylinder dimensions/segments")
                else:
                    values = numbers(numeric, op)
                    if values is not None:
                        if op == "sphere" and values[3] <= 0:
                            add("error", "invalid_geometry", file_path, line, "sphere radius must be positive")
                        if op in ("quad", "triangle"):
                            u, v = values[3:6], values[6:9]
                            cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
                                     u[0] * v[1] - u[1] * v[0])
                            if sum(value * value for value in cross) <= 1e-24:
                                add("error", "invalid_geometry", file_path, line, f"degenerate {op}")
                saw_geometry = True
                if current_object:
                    object_names.add(current_object)
                    if material_kinds.get(args[0]) in ("light", "materialx"):
                        light_objects.add(current_object)
        elif op == "obj":
            if len(args) not in (2, 14):
                add("error", "invalid_row", file_path, line,
                    "obj expects material, path, and optional 12-value transform")
            else:
                require_material(args[0], file_path, line)
                asset(args[1], file_path, line, "OBJ mesh")
                if len(args) == 14 and numbers(args[2:], "OBJ transform") is not None:
                    add("warning", "transform_unverified", file_path, line,
                        "OBJ transform syntax is valid; singularity is not checked here")
                saw_geometry = True
                if current_object:
                    object_names.add(current_object)
                    light_objects.add(current_object)  # OBJ may contain emissive materials.
        elif op in ("albedo-map", "normal-map", "opacity-map", "envmap"):
            max_args = 2 if op in ("albedo-map", "envmap") else 1
            if not 1 <= len(args) <= max_args:
                add("error", "invalid_row", file_path, line, f"{op} has an invalid number of arguments")
                continue
            if op == "albedo-map":
                if len(args) == 2 and args[0] in material_names:
                    asset(args[1], file_path, line, "albedo map")
                elif len(args) == 1 and args[0] in material_names:
                    add("error", "invalid_row", file_path, line,
                        "material albedo-map requires a PFM path after the material name")
                elif len(args) == 2:
                    add("error", "invalid_row", file_path, line,
                        "global albedo-map takes one path; material form needs a defined material")
                else:
                    asset(args[0], file_path, line, "albedo map")
            else:
                asset(args[0], file_path, line, f"{op} asset")
            if op == "envmap" and len(args) == 2:
                scale = numbers(args[1:], "envmap scale")
                if scale is not None and scale[0] <= 0:
                    add("error", "invalid_number", file_path, line, "envmap scale must be positive")
        elif op == "env":
            if exact(3):
                values = numbers(args, "environment color")
                if values is not None and min(values) < 0:
                    add("error", "invalid_number", file_path, line, "environment color must be nonnegative")
        else:
            add("error", "unknown_command", file_path, line, f"unknown scene command {op!r}", op)

    # Resolve prefixes after all included geometry has been read, like the renderer.
    prefix_membership_count = 0
    for name,prefix in object_set_prefixes.items():
        file_path,line,_ = object_sets[name]
        matches = [item for item in object_names if item.startswith(prefix)]
        prefix_membership_count += len(matches)
        if prefix_membership_count > 4 * 1024 * 1024:
            add("error", "object_set_size", file_path, line, "object-set expansion exceeds membership limit", name)
            break
        if not matches:
            add("error", "empty_object_set_prefix", file_path, line, f"object-set-prefix {name!r} matches no objects", name)
        object_sets[name] = (file_path,line,matches)

    # Match the renderer's bounded recursive expansion and @-name ambiguity.
    resolved_sets = {}
    set_states = {}
    set_heights = {}
    membership_count = 0
    def resolve_set(name, depth):
        nonlocal membership_count
        file_path,line,members = object_sets[name]
        if depth > 64:
            add("error", "object_set_depth", file_path, line, "object-set nesting exceeds 64 levels", name)
            return set()
        if set_states.get(name) == 1:
            add("error", "object_set_cycle", file_path, line, f"object-set cycle at {name!r}", name)
            return set()
        if set_states.get(name) == 2:
            if depth - 1 + set_heights[name] > 64:
                add("error", "object_set_depth", file_path, line, "object-set nesting exceeds 64 levels", name)
            return resolved_sets[name]
        set_states[name] = 1
        result = set()
        height = 1
        for member in members:
            direct = member in object_names
            nested = member.startswith('@') and member[1:] in object_sets
            if direct and nested:
                add("error", "ambiguous_object_set_member", file_path, line,
                    f"ambiguous object and object-set {member!r}", member)
                continue
            if direct:
                additions = (member,)
            elif nested:
                additions = resolve_set(member[1:], depth + 1)
                height = max(height, 1 + set_heights.get(member[1:], 0))
            else:
                add("error", "unresolved_object_set_member", file_path, line,
                    f"unknown object or nested object-set {member!r} in {name!r}", member)
                continue
            for item in additions:
                if item not in result:
                    result.add(item)
                    membership_count += 1
                    if membership_count > 4 * 1024 * 1024:
                        add("error", "object_set_size", file_path, line,
                            "object-set expansion exceeds membership limit", name)
                        raise ValueError("object-set expansion exceeds membership limit")
        set_states[name] = 2
        set_heights[name] = height
        resolved_sets[name] = result
        return result
    try:
        for name in object_sets:
            resolve_set(name, 1)
    except ValueError:
        pass  # The diagnostic above already explains the bounded failure.
    for file_path,line,light,target in pending_links:
        direct_light = light in light_objects
        light_group = light.startswith('@') and light[1:] in object_sets
        if direct_light and light_group:
            add("error", "ambiguous_link_light", file_path, line,
                f"ambiguous light object and object-set {light!r}", light)
        elif light_group:
            for member in resolved_sets.get(light[1:], ()):
                if member not in light_objects:
                    add("error", "non_light_object_set_member", file_path, line,
                        f"object-set member {member!r} is not a named light", member)
        elif not direct_light:
            add("error", "unresolved_light_object", file_path, line,
                f"unknown named light object or light object-set {light!r}", light)
        direct = target in object_names
        group = target.startswith('@') and target[1:] in object_sets
        if direct and group:
            add("error", "ambiguous_link_object", file_path, line, f"ambiguous linked object and object-set {target!r}", target)
        elif not direct and not group:
            if target.startswith('@'):
                add("error", "unresolved_object_set", file_path, line, f"unknown linked object-set {target!r}", target)
            else:
                add("error", "unresolved_link_object", file_path, line, f"unknown linked object {target!r}", target)
    for required, code, label in ((saw_size, "missing_size", "size"),
                                  (saw_camera, "missing_camera", "camera"),
                                  (saw_geometry, "missing_geometry", "geometry")):
        if not required:
            add("error", code, scene_path, 0, f"scene has no valid {label} command")
    return scene_path, diagnostics


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path, help="input .rt scene; read-only")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON diagnostics")
    args = parser.parse_args(argv)
    scene, diagnostics = check_scene(args.scene)
    if args.json:
        print(json.dumps({"scene": str(scene), "diagnostics": [asdict(item) for item in diagnostics]},
                         ensure_ascii=False, indent=2))
    elif diagnostics:
        for item in diagnostics:
            location = f":{item.line}" if item.line else ""
            reference = f" [{item.reference}]" if item.reference else ""
            print(f"{item.severity.upper()} {item.file}{location} {item.code}: {item.message}{reference}")
    else:
        print(f"OK {scene}: no issues found")
    return 1 if any(item.severity == "error" for item in diagnostics) else 0


if __name__ == "__main__":
    raise SystemExit(main())
