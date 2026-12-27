"""Bake rounded furniture edges into independent Bedroom OBJ assets (bpy 4.3)."""
import argparse
import json
from pathlib import Path
import math
import sys

import bpy
import bmesh
from mathutils.bvhtree import BVHTree
import shutil


def bake(source, output, width):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=str(source), forward_axis="NEGATIVE_Z", up_axis="Y")
    obj, = bpy.context.selected_objects
    mesh = obj.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    # Exporters duplicate position records along UV seams. Weld positions only.
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=.000004)
    bm.normal_update()
    edges = [e for e in bm.edges if e.is_manifold and e.calc_length()>.035
             and all(other.calc_length()>width*2.1 for v in e.verts for other in v.link_edges)
             and math.radians(38)<e.calc_face_angle()<math.radians(65)]
    surface = BVHTree.FromBMesh(bm)
    before = sum(len(face.verts)-2 for face in bm.faces)
    # Some triangulated corners produce long miters. Reject the incident
    # edges locally and retry from the original mesh, never stack bevels.
    bm.edges.index_update()
    selected = {e.index for e in edges}
    from mathutils.kdtree import KDTree
    vertices = KDTree(len(bm.verts))
    bm.verts.index_update()
    bm.verts.ensure_lookup_table()
    for vert in bm.verts:
        vertices.insert(vert.co, vert.index)
    vertices.balance()
    for _ in range(10):
        trial = bm.copy()
        trial.edges.ensure_lookup_table()
        if selected:
            bmesh.ops.bevel(trial, geom=[trial.edges[i] for i in sorted(selected)], offset=width,
                            segments=3, profile=.5, affect="EDGES", clamp_overlap=False)
        trial.normal_update()
        deviation = max(surface.find_nearest(v.co)[3] for v in trial.verts)
        bad = {vertices.find(v.co)[1] for v in trial.verts if surface.find_nearest(v.co)[3]>width}
        if not bad and deviation <= width:
            break
        trial.free()
        selected -= {e.index for i in bad for e in bm.verts[i].link_edges}
    else:
        selected.clear()
        trial = bm.copy()
    count = len(selected)
    bm.free()
    bm = trial
    if deviation > width or not count:
        bm.free()
        shutil.copyfile(source, output)
        return dict(source=source.name, edges=0, before=before, after=before, skipped_mm=deviation*1000)
    bmesh.ops.triangulate(bm, faces=list(bm.faces))
    bmesh.ops.dissolve_degenerate(bm, edges=list(bm.edges), dist=.000003)
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    mesh.validate()
    if not mesh.uv_layers or mesh.validate():
        raise ValueError(f"invalid mesh after bevel: {source}")
    for poly in mesh.polygons:
        poly.use_smooth = True
    weighted = obj.modifiers.new("Preserve flat faces", "WEIGHTED_NORMAL")
    weighted.weight = 40
    bpy.ops.wm.obj_export(filepath=str(output), export_selected_objects=True, export_materials=False,
                          export_triangulated_mesh=True, forward_axis="NEGATIVE_Z", up_axis="Y")
    return dict(source=source.name, edges=count, deviation_mm=deviation*1000, before=before, after=len(mesh.loop_triangles))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mm", type=float, default=.6)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else None)
    if not 0 < args.mm <= 1:
        parser.error("bevel width must be in (0,1] mm")
    output = args.output.resolve()
    output.mkdir(parents=True)
    files = {s.split()[2] for s in args.scene.read_text().splitlines() if s.startswith("obj WoodFurnitureBSDF ")}
    if not files:
        raise ValueError("no Bedroom furniture")
    stats = [bake(args.scene.resolve().parent/name, output/Path(name).name, args.mm*.001)
             for name in sorted(files)]
    (output/"bevel.json").write_text(json.dumps(dict(mm=args.mm, meshes=stats), indent=2))
    print(stats)


if __name__ == "__main__":
    main()
