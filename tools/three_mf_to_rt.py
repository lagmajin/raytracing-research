#!/usr/bin/env python3
"""Convert a static geometry-only 3MF package to an .rt include and OBJ files."""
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
    resources = {}
    for element in resource_blocks[0]:
        need(element.tag == tag('object'), 'material and extension resources are unsupported')
        attrs(element, ('id', 'name', 'partnumber', 'type'))
        need(element.get('type', 'model') == 'model', 'only model objects are supported')
        identifier = element.get('id', '')
        need(re.fullmatch(r'[0-9]+', identifier) and int(identifier) > 0 and identifier not in resources, 'invalid or duplicate object id')
        resources[identifier] = element
    need(len(resources) <= 100_000, 'too many objects')
    scene = [f'# 3MF unit: {unit}; coordinates retain source units.', f'material {prefix}_default diffuse 0.8 0.8 0.8']
    meshes, total, instance_triangles = {}, 0, 0
    for identifier, element in resources.items():
        need(len(element) == 1 and element[0].tag in (tag('mesh'), tag('components')), 'object requires exactly one mesh or components')
        if element[0].tag != tag('mesh'):
            continue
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
            attrs(t, ('v1', 'v2', 'v3'))
            indices = tuple(int(t.attrib[k]) for k in ('v1', 'v2', 'v3'))
            need(all(0 <= i < len(vertices) for i in indices), 'triangle index out of range')
            p, q, r = (vertices[i] for i in indices)
            u, v = [q[k]-p[k] for k in range(3)], [r[k]-p[k] for k in range(3)]
            area = math.hypot(u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
            need(math.isfinite(area) and area > 1e-12, 'triangle is degenerate or too small for OBJ loader')
            triangles.append(indices)
        need(triangles, 'mesh has no triangles')
        total += len(vertices) + len(triangles)
        need(total <= 2_000_000, 'total mesh size exceeds import limit')
        for warning in dxr_precision_info((tuple(vertices[i] for i in triangle) for triangle in triangles)):
            print('DXR warning: '+warning, file=sys.stderr)
        name = f'mesh_{identifier}.obj'
        with (out/name).open('w', encoding='ascii', newline='\n') as stream:
            for p in vertices: stream.write('v '+' '.join(format(x, '.17g') for x in p)+'\n')
            for t in triangles: stream.write('f '+' '.join(str(i+1) for i in t)+'\n')
        meshes[identifier] = (name, len(triangles))
    def walk(identifier, parent, ancestors, depth):
        nonlocal instance_triangles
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
