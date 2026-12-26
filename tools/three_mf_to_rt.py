#!/usr/bin/env python3
"""Convert a static 3MF package with core base materials to an .rt include and OBJ files."""
import argparse
import math
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET
import zipfile

from ply_to_rt import dxr_precision_info

CORE = 'http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
START = 'http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel'
LIMIT = 256 * 1024 * 1024
IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)


def need(condition, message):
    if not condition:
        raise ValueError(message)


def xml(data):
    text = data.decode('utf-8-sig')
    need('<!DOCTYPE' not in text.upper() and '<!ENTITY' not in text.upper(), 'DTD and entity declarations are unsupported')
    return ET.fromstring(text)


def package_model(path):
    need(path.stat().st_size <= LIMIT, 'package is too large')
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        need(len(infos) <= 10000, 'too many package entries')
        names = [entry.filename for entry in infos]
        need(len(set(names)) == len(names), 'duplicate package entry')
        def read(name):
            entry = archive.getinfo(name)
            need(entry.file_size <= LIMIT and not entry.flag_bits & 1, 'model part too large or encrypted')
            return archive.read(entry)
        rels = xml(read('_rels/.rels'))
        need(rels.tag == f'{{{REL}}}Relationships', 'invalid package relationships')
        starts = [e for e in rels if e.tag == f'{{{REL}}}Relationship' and e.get('Type') == START]
        need(len(starts) == 1, 'package must have one 3D model start relationship')
        target = starts[0].get('Target', '')
        parts = urlsplit(target)
        need(starts[0].get('TargetMode', 'Internal') == 'Internal' and not parts.scheme and not parts.netloc and not parts.query and not parts.fragment, 'external model targets are unsupported')
        target = unquote(parts.path).lstrip('/')
        need(target and '\\' not in target and all(p not in ('.', '..', '') for p in PurePosixPath(target).parts), 'invalid model part path')
        return xml(read(target))


def transform(text):
    if text is None:
        return IDENTITY
    values = [float(v) for v in text.split()]
    need(len(values) == 12 and all(math.isfinite(v) for v in values), 'invalid 3MF transform')
    # 3MF stores a row-vector 4x3 matrix. Transpose into our column-vector convention.
    return (values[0], values[3], values[6], values[9],
            values[1], values[4], values[7], values[10],
            values[2], values[5], values[8], values[11], 0., 0., 0., 1.)


def mul(a, b):
    return tuple(sum(a[r*4+k]*b[k*4+c] for k in range(4)) for r in range(4) for c in range(4))


def attrs(element, allowed):
    need(set(element.attrib) <= set(allowed), f'unsupported attributes on {element.tag}')


def convert(model, out, prefix):
    tag = lambda local: f'{{{CORE}}}{local}'
    need(model.tag == tag('model'), 'expected 3MF core model')
    attrs(model, ('unit', '{http://www.w3.org/XML/1998/namespace}lang'))
    unit = model.get('unit', 'millimeter')
    need(unit in ('micron', 'millimeter', 'centimeter', 'inch', 'foot', 'meter'), 'unsupported model unit')
    need(all(e.tag in (tag('resources'), tag('build'), tag('metadata')) for e in model), 'unsupported model extension')
    resource_blocks, builds = model.findall(tag('resources')), model.findall(tag('build'))
    need(len(resource_blocks) == 1 and len(builds) == 1, 'model requires one resources and build element')
    resources, material_groups, resource_ids = {}, {}, set()
    scene = [f'# 3MF unit: {unit}; coordinates retain source units.', f'material {prefix}_default diffuse 0.8 0.8 0.8']
    for element in resource_blocks[0]:
        need(element.tag in (tag('object'), tag('basematerials')), 'unsupported material or extension resource')
        identifier = element.get('id', '')
        need(re.fullmatch(r'[0-9]+', identifier) and int(identifier) > 0 and int(identifier) not in resource_ids, 'invalid or duplicate resource id')
        resource_ids.add(int(identifier))
        identifier = str(int(identifier))
        if element.tag == tag('object'):
            attrs(element, ('id', 'name', 'partnumber', 'type', 'pid', 'pindex'))
            need(element.get('type', 'model') == 'model', 'only model objects are supported')
            resources[identifier] = element
        else:
            attrs(element, ('id',))
            material_groups[identifier] = []
            for base in element:
                need(base.tag == tag('base') and not list(base), 'unsupported base material element')
                attrs(base, ('name', 'displaycolor'))
                need(base.get('name') is not None, 'base material requires a name')
                color = base.get('displaycolor', '')
                need(re.fullmatch(r'#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?', color) is not None, 'invalid displaycolor')
                need(len(color) == 7 or color[7:9].lower() == 'ff', 'transparent base materials are unsupported')
                def linear(value):
                    c = int(value, 16)/255
                    return c/12.92 if c <= .04045 else ((c+.055)/1.055)**2.4
                rgb = tuple(linear(color[i:i+2]) for i in (1, 3, 5))
                name = f'{prefix}_mat_{identifier}_{len(material_groups[identifier])}'
                material_groups[identifier].append(name)
                scene.append(f'material {name} diffuse '+' '.join(format(c, '.17g') for c in rgb))
            need(material_groups[identifier], 'base materials group is empty')
    need(len(resource_ids) <= 100_000, 'too many resources')
    def material(pid, index):
        need(pid is not None and re.fullmatch(r'[0-9]+', pid), 'invalid property group id')
        pid = str(int(pid))
        need(pid in material_groups, 'unknown or unsupported property group')
        need(index is not None and re.fullmatch(r'[0-9]+', index), 'invalid material index')
        offset = int(index)
        need(offset < len(material_groups[pid]), 'material index out of range')
        return material_groups[pid][offset]
    meshes, total, instance_triangles = {}, 0, 0
    for identifier, element in resources.items():
        need(len(element) == 1 and element[0].tag in (tag('mesh'), tag('components')), 'object requires exactly one mesh or components')
        if element[0].tag != tag('mesh'):
            need(element.get('pid') is None and element.get('pindex') is None, 'components object cannot specify material')
            continue
        object_pid, object_index = element.get('pid'), element.get('pindex')
        need((object_pid is None) == (object_index is None), 'object material requires both pid and pindex')
        object_material = material(object_pid, object_index) if object_pid is not None else f'{prefix}_default'
        mesh = element[0]
        need(len(mesh) == 2 and mesh[0].tag == tag('vertices') and mesh[1].tag == tag('triangles'), 'mesh requires vertices and triangles')
        vertices, triangles = [], []
        for v in mesh[0]:
            need(v.tag == tag('vertex'), 'unsupported vertex element')
            attrs(v, ('x', 'y', 'z'))
            point = tuple(float(v.attrib[k]) for k in ('x', 'y', 'z'))
            need(all(math.isfinite(x) for x in point), 'non-finite vertex')
            vertices.append(point)
        need(vertices, 'mesh has no vertices')
        for t in mesh[1]:
            need(t.tag == tag('triangle'), 'unsupported triangle element')
            attrs(t, ('v1', 'v2', 'v3', 'pid', 'p1', 'p2', 'p3'))
            indices = tuple(int(t.attrib[k]) for k in ('v1', 'v2', 'v3'))
            need(all(0 <= i < len(vertices) for i in indices), 'triangle index out of range')
            p, q, r = (vertices[i] for i in indices)
            u, v = [q[k]-p[k] for k in range(3)], [r[k]-p[k] for k in range(3)]
            area = math.hypot(u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
            need(math.isfinite(area) and area > 1e-12, 'triangle is degenerate or too small for OBJ loader')
            triangle_pid = t.get('pid')
            first = t.get('p1')
            if first is None:
                # With no p1, the object's property is the triangle default;
                # a triangle-level pid alone does not select a different property.
                if triangle_pid is not None:
                    need(object_pid is not None, 'triangle material requires an object default or p1')
                    need(re.fullmatch(r'[0-9]+', triangle_pid) and str(int(triangle_pid)) in material_groups, 'unknown or unsupported property group')
                face_material = object_material
                for field in ('p2', 'p3'):
                    if t.get(field) is not None:
                        need(object_pid is not None and (triangle_pid is None or int(triangle_pid) == int(object_pid)), 'ambiguous triangle material without p1')
                        need(material(object_pid, t.get(field)) == face_material, 'base material gradients are unsupported')
            else:
                pid = triangle_pid if triangle_pid is not None else object_pid
                face_material = material(pid, first)
                for field in ('p2', 'p3'):
                    if t.get(field) is not None:
                        need(material(pid, t.get(field)) == face_material, 'base material gradients are unsupported')
            triangles.append((indices, face_material))
        need(triangles, 'mesh has no triangles')
        total += len(vertices) + len(triangles)
        need(total <= 2_000_000, 'total mesh size exceeds import limit')
        for warning in dxr_precision_info((tuple(vertices[i] for i in triangle) for triangle, _ in triangles)):
            print('DXR warning: '+warning, file=sys.stderr)
        name = f'mesh_{identifier}.obj'
        with (out/name).open('w', encoding='ascii', newline='\n') as stream:
            for p in vertices: stream.write('v '+' '.join(format(x, '.17g') for x in p)+'\n')
            current_material = None
            for indices, face_material in triangles:
                if face_material != current_material:
                    stream.write('usemtl '+face_material+'\n')
                    current_material = face_material
                stream.write('f '+' '.join(str(i+1) for i in indices)+'\n')
        meshes[identifier] = (name, len(triangles))
    def walk(identifier, parent, ancestors, depth):
        nonlocal instance_triangles
        need(identifier is not None and re.fullmatch(r'[0-9]+', identifier), 'invalid object reference')
        identifier = str(int(identifier))
        need(depth <= 128 and identifier not in ancestors, 'component cycle or excessive depth')
        need(identifier in resources, 'unknown object reference')
        node = resources[identifier][0]
        if node.tag == tag('mesh'):
            name, count = meshes[identifier]
            instance_triangles += count
            need(instance_triangles <= 1_000_000, 'instanced geometry exceeds import limit')
            need(all(math.isfinite(v) for v in parent), 'non-finite component transform')
            a = parent
            det = a[0]*(a[5]*a[10]-a[6]*a[9])-a[1]*(a[4]*a[10]-a[6]*a[8])+a[2]*(a[4]*a[9]-a[5]*a[8])
            need(math.isfinite(det) and abs(det) >= 1e-15, 'singular component transform')
            scene.append(f'obj {prefix}_default {name} '+' '.join(format(v, '.17g') for v in parent[:12]))
        else:
            need(len(node) > 0, 'empty components')
            for child in node:
                need(child.tag == tag('component'), 'unsupported components child')
                attrs(child, ('objectid', 'transform'))
                walk(child.get('objectid'), mul(parent, transform(child.get('transform'))), ancestors | {identifier}, depth+1)
    for item in builds[0]:
        need(item.tag == tag('item'), 'unsupported build item')
        attrs(item, ('objectid', 'transform', 'partnumber'))
        walk(item.get('objectid'), transform(item.get('transform')), set(), 0)
    need(instance_triangles > 0, 'build contains no meshes')
    (out/'scene.rt').write_text('\n'.join(scene)+'\n', encoding='ascii')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output_directory', type=Path)
    parser.add_argument('--material-prefix', default='mf3')
    args = parser.parse_args()
    try:
        need(not args.output_directory.exists(), 'output directory already exists')
        need(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', args.material_prefix) is not None, 'invalid material prefix')
        model = package_model(args.input)
        with tempfile.TemporaryDirectory(dir=args.output_directory.parent, prefix='.3mf-import-') as temp:
            target = Path(temp)/'result'
            target.mkdir()
            convert(model, target, args.material_prefix)
            os.rename(target, args.output_directory)
    except (ValueError, KeyError, OSError, UnicodeError, ET.ParseError, zipfile.BadZipFile, RecursionError) as exc:
        parser.exit(1, f'three_mf_to_rt: {exc}\n')


if __name__ == '__main__': main()
