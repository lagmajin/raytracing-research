#!/usr/bin/env python3
"""Convert a deliberately limited static glTF 2.0 scene to an .rt include and OBJ meshes."""
import argparse
import base64
import io
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
from urllib.parse import unquote, urlsplit

LIMIT = 256 * 1024 * 1024
IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)


def need(condition, message):
    if not condition:
        raise ValueError(message)


def index(items, i, what):
    need(isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(items), f"invalid {what} index")
    return items[i]


def read_file(path):
    need(path.stat().st_size <= LIMIT, f"file too large: {path}")
    return path.read_bytes()


def load(path):
    raw = read_file(path)
    binary = None
    if raw[:4] == b'glTF':
        need(len(raw) >= 20, 'truncated GLB header')
        magic, version, length = struct.unpack_from('<4sII', raw)
        need(version == 2 and length == len(raw), 'invalid GLB version or length')
        cursor, chunks = 12, []
        while cursor < len(raw):
            need(cursor + 8 <= len(raw), 'truncated GLB chunk header')
            n, kind = struct.unpack_from('<II', raw, cursor)
            cursor += 8
            need(n % 4 == 0 and cursor + n <= len(raw), 'invalid GLB chunk length')
            chunks.append((kind, raw[cursor:cursor+n]))
            cursor += n
        need(chunks and chunks[0][0] == 0x4e4f534a, 'GLB JSON chunk must be first')
        need(sum(kind == 0x4e4f534a for kind, _ in chunks) == 1, 'duplicate JSON chunk')
        bins = [data for kind, data in chunks if kind == 0x004e4942]
        need(len(bins) <= 1, 'multiple GLB binary chunks')
        binary = bins[0] if bins else None
        raw = chunks[0][1]
    doc = json.loads(raw.decode('utf-8-sig'))
    need(isinstance(doc, dict) and doc.get('asset', {}).get('version') == '2.0', 'expected glTF 2.0')
    required = doc.get('extensionsRequired', [])
    need(isinstance(required,list) and all(isinstance(x,str) for x in required) and
         all(x == 'KHR_texture_transform' for x in required),
         'required glTF extension is unsupported')
    need(not doc.get('animations') and not doc.get('skins'), 'animations and skins are unsupported')
    buffers = []
    for i, buf in enumerate(doc.get('buffers', [])):
        uri = buf.get('uri')
        if uri is None:
            need(i == 0 and binary is not None, 'missing buffer URI or GLB binary chunk')
            data = binary
        elif uri.startswith('data:'):
            header, sep, encoded = uri.partition(',')
            need(sep and header.endswith(';base64') and len(encoded) <= (LIMIT * 4 // 3 + 8), 'invalid data URI')
            data = base64.b64decode(encoded, validate=True)
        else:
            parsed = urlsplit(uri)
            need(not parsed.scheme and not parsed.netloc and not parsed.query and not parsed.fragment, 'only local buffer URIs are supported')
            data = read_file(path.parent / unquote(parsed.path))
        length = buf.get('byteLength')
        need(isinstance(length, int) and 0 <= length <= len(data) <= LIMIT, 'invalid buffer byteLength')
        buffers.append(data[:length])
    return doc, buffers


FORMATS = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
SIZES = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3}


def accessor(doc, buffers, idx, expected, allowed):
    acc = index(doc.get('accessors', []), idx, 'accessor')
    need('sparse' not in acc and 'bufferView' in acc, 'sparse or unbacked accessors are unsupported')
    typ, component = acc.get('type'), acc.get('componentType')
    need(typ == expected and component in allowed, f'unsupported {expected} accessor format')
    if expected == 'SCALAR': need(not acc.get('normalized'), 'indices cannot be normalized')
    if expected == 'VEC2' and component != 5126: need(acc.get('normalized') is True, 'integer texture coordinates must be normalized')
    view = index(doc.get('bufferViews', []), acc['bufferView'], 'bufferView')
    data = index(buffers, view.get('buffer'), 'buffer')
    code, size = FORMATS[component]
    width = size * SIZES[typ]
    vo, vl = view.get('byteOffset', 0), view.get('byteLength')
    ao, count = acc.get('byteOffset', 0), acc.get('count')
    stride = view.get('byteStride', width)
    need(all(isinstance(x, int) and not isinstance(x, bool) for x in (vo, vl, ao, count, stride)), 'invalid accessor offsets')
    need(vo >= 0 and vl >= 0 and ao >= 0 and 0 < count <= 1_000_000 and stride >= width and stride % size == 0 and (vo+ao) % size == 0, 'invalid accessor layout')
    need(vo + vl <= len(data) and ao + (count-1)*stride + width <= vl, 'accessor exceeds bufferView')
    result = []
    for i in range(count):
        values = struct.unpack_from('<' + code*SIZES[typ], data, vo+ao+i*stride)
        if acc.get('normalized'):
            need(component in (5120, 5121, 5122, 5123), 'invalid normalized accessor')
            div = {5120: 127, 5121: 255, 5122: 32767, 5123: 65535}[component]
            values = tuple(max(-1., v/div) for v in values)
        need(all(math.isfinite(v) for v in values), 'non-finite accessor value')
        result.append(values)
    return result


def matrix(node):
    if 'matrix' in node:
        need(not any(k in node for k in ('translation', 'rotation', 'scale')), 'matrix and TRS cannot coexist')
        m = node['matrix']
        need(len(m) == 16 and all(isinstance(x, (int, float)) and math.isfinite(x) for x in m), 'invalid node matrix')
        m = tuple(m[c*4+r] for r in range(4) for c in range(4))
        need(m[12:] == (0, 0, 0, 1), 'node matrix must be affine')
        return m
    t, q, s = node.get('translation', [0, 0, 0]), node.get('rotation', [0, 0, 0, 1]), node.get('scale', [1, 1, 1])
    need(len(t) == 3 and len(q) == 4 and len(s) == 3 and all(isinstance(x, (int, float)) and math.isfinite(x) for x in (*t, *q, *s)), 'invalid node TRS')
    length = math.sqrt(sum(x*x for x in q))
    need(abs(length-1) < 1e-4, 'rotation quaternion must have unit length')
    x, y, z, w = (v/length for v in q)
    rot = (1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w), 2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w), 2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y))
    return tuple(rot[r*3+c]*s[c] if c < 3 else t[r] for r in range(3) for c in range(4)) + (0., 0., 0., 1.)


def mul(a, b):
    return tuple(sum(a[r*4+k]*b[k*4+c] for k in range(4)) for r in range(4) for c in range(4))


def image_bytes(doc, buffers, image_id, base):
    image = index(doc.get('images', []), image_id, 'image')
    need(not image.get('extensions'), 'image extensions are unsupported')
    if 'uri' in image:
        uri = image['uri']
        if uri.startswith('data:'):
            header, sep, encoded = uri.partition(',')
            need(sep and header in ('data:image/png;base64', 'data:image/jpeg;base64') and len(encoded) <= LIMIT*4//3+8, 'invalid image data URI')
            data = base64.b64decode(encoded, validate=True)
        else:
            parsed = urlsplit(uri)
            need(not parsed.scheme and not parsed.netloc and not parsed.query and not parsed.fragment, 'only local image URIs are supported')
            data = read_file(base / unquote(parsed.path))
    else:
        need(image.get('mimeType') in ('image/png', 'image/jpeg'), 'embedded image must be PNG or JPEG')
        view = index(doc.get('bufferViews', []), image.get('bufferView'), 'image bufferView')
        data = index(buffers, view.get('buffer'), 'image buffer')
        start, size = view.get('byteOffset', 0), view.get('byteLength')
        need(isinstance(start, int) and isinstance(size, int) and start >= 0 and 0 <= size <= LIMIT and start+size <= len(data), 'invalid image bufferView')
        data = data[start:start+size]
    need(data.startswith(b'\x89PNG\r\n\x1a\n') or data.startswith(b'\xff\xd8\xff'), 'only PNG and JPEG textures are supported')
    return data


def base_color_transform(info):
    """Return a supported KHR_texture_transform as scale and offset.

    The renderer has per-material axis-aligned UV transforms, but no rotation
    or alternate UV set. Reject those rather than silently changing the image.
    """
    need(isinstance(info,dict), 'invalid base-color texture info')
    extensions=info.get('extensions',{})
    need(isinstance(extensions,dict) and not (set(extensions)-{'KHR_texture_transform'}),
         'unsupported base-color texture extension')
    transform=extensions.get('KHR_texture_transform',{})
    need(isinstance(transform,dict) and not (set(transform)-{'offset','scale','rotation','texCoord','extras'}),
         'invalid KHR_texture_transform')
    source_texcoord=info.get('texCoord',0)
    need(type(source_texcoord) is int and source_texcoord>=0, 'invalid texture texCoord')
    texcoord=transform.get('texCoord',source_texcoord)
    need(type(texcoord) is int and texcoord==0, 'only TEXCOORD_0 is supported')
    scale=transform.get('scale',[1,1]); offset=transform.get('offset',[0,0])
    def pair(value):
        return (isinstance(value,list) and len(value)==2 and
                all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) and abs(x)<=3.402823466e38 for x in value))
    need(pair(scale) and pair(offset) and all(x!=0 for x in scale),
         'KHR_texture_transform needs finite nonzero scale and finite offset')
    rotation=transform.get('rotation',0)
    need(isinstance(rotation,(int,float)) and not isinstance(rotation,bool) and math.isfinite(rotation) and rotation==0,
         'KHR_texture_transform rotation is unsupported')
    return scale,offset


def convert(doc, buffers, out, base, prefix, ignore_cameras=False, scene_index=None, scene_name=None, pbr_approx=False, emissive_approx=False):
    need(ignore_cameras or not doc.get('cameras'), 'glTF cameras are unsupported; use --ignore-cameras and supply a camera in the parent .rt scene')
    materials = doc.get('materials', [])
    scene_lines = ['# Generated glTF material approximation.', f'material {prefix}_default '+('ggx 1 1 1 1' if pbr_approx else 'diffuse 1 1 1')]
    for i, mat in enumerate(materials):
        pbr = mat.get('pbrMetallicRoughness', {})
        need(not mat.get('extensions') and not pbr.get('metallicRoughnessTexture') and not any(k in mat for k in ('normalTexture', 'occlusionTexture', 'emissiveTexture')), 'non-base-color textures and material extensions are unsupported')
        need(mat.get('alphaMode', 'OPAQUE') == 'OPAQUE', 'alpha materials are unsupported')
        emissive=mat.get('emissiveFactor',[0,0,0])
        need(isinstance(emissive,list) and len(emissive)==3 and all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and 0<=v<=1 for v in emissive), 'invalid emissiveFactor')
        is_emissive=any(emissive)
        if is_emissive:
            need(emissive_approx, 'emissive materials require --emissive-approx')
            need(not mat.get('doubleSided',False), 'double-sided emissive materials are unsupported')
            need('baseColorTexture' not in pbr, 'emissive approximation does not support base-color textures')
        color = pbr.get('baseColorFactor', [1, 1, 1, 1])
        need(len(color) == 4 and all(isinstance(v, (int, float)) and math.isfinite(v) and 0 <= v <= 1 for v in color), 'invalid baseColorFactor')
        kind='diffuse'
        alpha=''
        if pbr_approx or is_emissive:
            metallic=pbr.get('metallicFactor',1)
            roughness=pbr.get('roughnessFactor',1)
            need(all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and 0<=v<=1 for v in (metallic,roughness)), 'metallicFactor and roughnessFactor must be finite numbers in [0,1]')
        if pbr_approx and not is_emissive:
            need(metallic in (0,1), 'PBR approximation supports metallicFactor 0 or 1 only')
            need(not mat.get('doubleSided',False), 'PBR approximation does not support double-sided materials')
            if metallic==1:
                kind='ggx'
                alpha=' '+format(max(.125,roughness*roughness),'.17g')
        if is_emissive:
            kind='light'
            color=emissive
        scene_lines.append('material {}_mat_{} {} {}{}'.format(prefix, i, kind, ' '.join(format(v, '.17g') for v in color[:3]),alpha))
        if 'baseColorTexture' in pbr:
            info = pbr['baseColorTexture']
            scale,offset=base_color_transform(info)
            texture = index(doc.get('textures', []), info.get('index'), 'texture')
            need(not texture.get('extensions'), 'texture extensions are unsupported')
            if 'sampler' in texture:
                sampler = index(doc.get('samplers', []), texture['sampler'], 'sampler')
                need(sampler.get('wrapS', 10497) == 10497 and sampler.get('wrapT', 10497) == 10497, 'only REPEAT texture wrap is supported')
                need(sampler.get('magFilter', 9729) == 9729 and sampler.get('minFilter', 9987) in (9729, 9987), 'only linear texture filtering is supported')
            try:
                from image_to_pfm import load_image, convert as convert_image, write_pfm
                rgba, has_alpha = load_image(io.BytesIO(image_bytes(doc, buffers, texture.get('source'), base)))
                rgb, magic = convert_image(rgba, has_alpha, 'srgb', 'rgb', 'ignore', (0, 0, 0))
                filename = f'base_color_{i}.pfm'
                write_pfm(out/filename, rgb, magic, False)
            except ImportError as exc:
                raise ValueError('texture import requires NumPy and Pillow') from exc
            scene_lines.append(f'albedo-map {prefix}_mat_{i} {filename}')
            if scale != [1,1] or offset != [0,0]:
                values=' '.join(format(v,'.17g') for v in (*scale,*offset))
                scene_lines.append(f'uv-transform {prefix}_mat_{i} {values}')
    mesh_files, mesh_triangles = [], []
    total_vertices = total_indices = 0
    for mesh_index, mesh in enumerate(doc.get('meshes', [])):
        need(not mesh.get('weights'), 'morph targets are unsupported')
        lines, offset, tex_offset, normal_offset, triangle_count = [], 0, 0, 0, 0
        for primitive in mesh.get('primitives', []):
            mode = primitive.get('mode', 4)
            need(isinstance(mode, int) and not isinstance(mode, bool) and mode in (4, 5, 6) and not primitive.get('targets') and not primitive.get('extensions'), 'only uncompressed TRIANGLES, TRIANGLE_STRIP and TRIANGLE_FAN without morph targets are supported')
            attrs = primitive.get('attributes', {})
            need('POSITION' in attrs and not any(k.startswith(('JOINTS_', 'WEIGHTS_')) for k in attrs), 'POSITION required; skinning unsupported')
            need(not any(k.startswith('COLOR_') for k in attrs), 'vertex colors are unsupported')
            pos = accessor(doc, buffers, attrs['POSITION'], 'VEC3', (5126,))
            normals = accessor(doc, buffers, attrs['NORMAL'], 'VEC3', (5126,)) if 'NORMAL' in attrs else None
            uv = accessor(doc, buffers, attrs['TEXCOORD_0'], 'VEC2', (5126, 5121, 5123)) if 'TEXCOORD_0' in attrs else None
            need((normals is None or len(normals) == len(pos)) and (uv is None or len(uv) == len(pos)), 'attribute counts differ')
            need(normals is None or all(sum(x*x for x in n) > 1e-24 for n in normals), 'zero normal')
            ids = [int(v[0]) for v in accessor(doc, buffers, primitive['indices'], 'SCALAR', (5121, 5123, 5125))] if 'indices' in primitive else list(range(len(pos)))
            need(len(ids) >= 3 and all(0 <= i < len(pos) for i in ids), 'invalid triangle indices')
            need(mode != 4 or len(ids) % 3 == 0, 'TRIANGLES index count must be a multiple of three')
            total_vertices += len(pos)
            expanded_count = len(ids) if mode == 4 else (len(ids)-2)*3
            total_indices += expanded_count
            need(total_vertices <= 1_000_000 and total_indices <= 3_000_000, 'total geometry exceeds import limit')
            if mode == 4:
                triangles = (tuple(ids[j:j+3]) for j in range(0, len(ids), 3))
            elif mode == 5:
                # Winding alternates in a triangle strip.
                triangles = ((ids[j+1], ids[j], ids[j+2]) if j & 1 else
                             (ids[j], ids[j+1], ids[j+2]) for j in range(len(ids)-2))
            else:
                triangles = ((ids[0], ids[j+1], ids[j+2]) for j in range(len(ids)-2))
            expanded = []
            for tri in triangles:
                p, q, r = (pos[i] for i in tri)
                u, v = [q[k]-p[k] for k in range(3)], [r[k]-p[k] for k in range(3)]
                area2 = math.hypot(u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
                # Strips and fans may use exact degenerates to connect surfaces.
                if mode in (5, 6) and area2 == 0:
                    continue
                need(math.isfinite(area2) and area2 > 1e-12, 'triangle is degenerate or too small for the OBJ loader')
                expanded.extend(tri)
            need(expanded, 'primitive contains no usable triangles')
            ids = expanded
            triangle_count += len(ids)//3
            material = primitive.get('material')
            if material is not None:
                used_material = index(materials, material, 'material')
                need('baseColorTexture' not in used_material.get('pbrMetallicRoughness', {}) or uv is not None,
                     'base color texture requires TEXCOORD_0')
            lines.append(f'usemtl {prefix}_default' if material is None else f'usemtl {prefix}_mat_{material}')
            lines.extend('v ' + ' '.join(format(x, '.17g') for x in p) for p in pos)
            # The PFM loader stores the top image row first, matching glTF's UV origin.
            if uv: lines.extend('vt ' + ' '.join(format(x, '.17g') for x in p) for p in uv)
            if normals: lines.extend('vn ' + ' '.join(format(x, '.17g') for x in p) for p in normals)
            # Keep vertex, texture and normal index streams independently aligned.
            refs = []
            for i in ids:
                v = offset + i + 1
                tex = tex_offset + i + 1 if uv else ''
                normal = normal_offset + i + 1 if normals else ''
                refs.append(f'{v}/{tex}/{normal}' if normals else f'{v}/{tex}' if uv else str(v))
            lines.extend('f ' + ' '.join(refs[i:i+3]) for i in range(0, len(refs), 3))
            offset += len(pos)
            tex_offset += len(pos) if uv else 0
            normal_offset += len(pos) if normals else 0
        need(offset > 0, 'mesh has no supported primitives')
        name = f'mesh_{mesh_index}.obj'
        (out/name).write_text('\n'.join(lines)+'\n', encoding='ascii')
        mesh_files.append(name)
        mesh_triangles.append(triangle_count)
    scenes = doc.get('scenes', [])
    need(scenes, 'glTF scene is required')
    if scene_name is not None:
        matches = [i for i, candidate in enumerate(scenes) if candidate.get('name') == scene_name]
        need(len(matches) == 1, 'scene name must match exactly one scene')
        scene_index = matches[0]
    scene = index(scenes, doc.get('scene', 0) if scene_index is None else scene_index, 'scene')
    nodes = doc.get('nodes', [])
    seen = set()
    instantiated_triangles = 0
    def walk(i, parent, depth):
        nonlocal instantiated_triangles
        need(depth <= 128 and i not in seen, 'node cycle, repeated parent, or excessive depth')
        node = index(nodes, i, 'node')
        seen.add(i)
        need(len(seen) <= 100_000, 'too many scene nodes')
        need('skin' not in node and 'weights' not in node and not node.get('extensions'), 'node skin, weights or extensions unsupported')
        if 'camera' in node:
            index(doc.get('cameras', []), node['camera'], 'camera')
            need(ignore_cameras, 'glTF cameras require --ignore-cameras')
        transform = mul(parent, matrix(node))
        need(all(math.isfinite(v) for v in transform), 'node transform is not finite')
        if 'mesh' in node:
            name = index(mesh_files, node['mesh'], 'mesh')
            instantiated_triangles += mesh_triangles[node['mesh']]
            need(instantiated_triangles <= 1_000_000, 'instanced scene geometry exceeds import limit')
            a = transform
            det = a[0]*(a[5]*a[10]-a[6]*a[9])-a[1]*(a[4]*a[10]-a[6]*a[8])+a[2]*(a[4]*a[9]-a[5]*a[8])
            need(math.isfinite(det) and abs(det) >= 1e-15, 'singular or non-finite node transform')
            scene_lines.append('obj {}_default {} {}'.format(prefix, name, ' '.join(format(v, '.17g') for v in transform[:12])))
        for child in node.get('children', []): walk(child, transform, depth+1)
    for root in scene.get('nodes', []): walk(root, IDENTITY, 0)
    need(any(line.startswith('obj ') for line in scene_lines), 'scene contains no meshes')
    (out/'scene.rt').write_text('\n'.join(scene_lines)+'\n', encoding='ascii')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output_directory', type=Path, help='new directory for scene.rt and OBJ files')
    parser.add_argument('--material-prefix', default='gltf', help='unique prefix for imported material names')
    parser.add_argument('--ignore-cameras', action='store_true', help='omit glTF cameras and use the parent .rt camera')
    parser.add_argument('--pbr-approx', action='store_true', help='approximate constant metallic materials with the renderer GGX model')
    parser.add_argument('--emissive-approx', action='store_true', help='approximate constant emissive materials as emission-only lights')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--scene', type=int, help='zero-based glTF scene index (default: glTF default scene)')
    selection.add_argument('--scene-name', help='exact name of a uniquely named glTF scene')
    args = parser.parse_args()
    try:
        need(not args.output_directory.exists(), 'output directory already exists')
        need(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', args.material_prefix) is not None, 'material prefix must be an identifier of at most 64 characters')
        doc, buffers = load(args.input)
        with tempfile.TemporaryDirectory(dir=args.output_directory.parent, prefix='.gltf-import-') as temp:
            target = Path(temp)/'result'
            target.mkdir()
            convert(doc, buffers, target, args.input.parent, args.material_prefix, args.ignore_cameras, args.scene, args.scene_name, args.pbr_approx, args.emissive_approx)
            os.rename(target, args.output_directory)
        print('Imported static geometry. '+('Metallic materials use approximate GGX; dielectrics use diffuse.' if args.pbr_approx else 'Materials use diffuse base color; metallic and roughness are approximated.'), file=sys.stderr)
        if args.emissive_approx:
            print('Emissive materials become emission-only lights; their reflected component is omitted.', file=sys.stderr)
    except (ValueError, TypeError, KeyError, OSError, UnicodeError, struct.error, RecursionError) as exc:
        parser.exit(1, f'gltf_to_rt: {exc}\n')


if __name__ == '__main__':
    main()
