"""Exercise glTF/GLB import, transforms, attributes, failures and actual rendering."""
import base64
import json
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

CONVERTER = Path(__file__).resolve().parents[1] / 'tools/gltf_to_rt.py'
try:
    from PIL import Image
    import numpy  # noqa: F401
except ImportError:
    raise SystemExit(77)


def run(*args, ok=True):
    result = subprocess.run([sys.executable, str(CONVERTER), *map(str, args)], capture_output=True, text=True)
    assert (result.returncode == 0) == ok, result.stderr
    return result


def make_data():
    positions = ((-1., -1., 0.), (1., -1., 0.), (0., 1., 0.))
    blob = bytearray()
    for p, uv in zip(positions, ((0., 0.), (1., 0.), (.5, 1.))):
        blob += struct.pack('<8f', *p, 0, 0, 1, *uv)
    blob += struct.pack('<3H', 0, 1, 2)
    return bytes(blob)


def make_document(data):
    return {
        'asset': {'version': '2.0'},
        'buffers': [{'byteLength': len(data), 'uri': 'mesh.bin'}],
        'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': 96, 'byteStride': 32},
                        {'buffer': 0, 'byteOffset': 96, 'byteLength': 6}],
        'accessors': [
            {'bufferView': 0, 'byteOffset': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3'},
            {'bufferView': 0, 'byteOffset': 12, 'componentType': 5126, 'count': 3, 'type': 'VEC3'},
            {'bufferView': 0, 'byteOffset': 24, 'componentType': 5126, 'count': 3, 'type': 'VEC2'},
            {'bufferView': 1, 'componentType': 5123, 'count': 3, 'type': 'SCALAR'}],
        'materials': [{'pbrMetallicRoughness': {'baseColorFactor': [.25, .5, .75, 1]}}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'NORMAL': 1, 'TEXCOORD_0': 2}, 'indices': 3, 'material': 0}]}],
        'nodes': [{'translation': [.25, 0, 0], 'children': [1]}, {'mesh': 0, 'scale': [.5, 1, 1]}],
        'scenes': [{'nodes': [0]}], 'scene': 0}


def glb(doc, data):
    doc = json.loads(json.dumps(doc))
    del doc['buffers'][0]['uri']
    encoded = json.dumps(doc, separators=(',', ':')).encode()
    encoded += b' ' * (-len(encoded) % 4)
    data += b'\x00' * (-len(data) % 4)
    chunks = struct.pack('<I4s', len(encoded), b'JSON') + encoded + struct.pack('<I4s', len(data), b'BIN\x00') + data
    return struct.pack('<4sII', b'glTF', 2, 12+len(chunks)) + chunks


def test_topologies(d, renderer, dxr, common):
    # Four vertices describe one square, ordered independently for each topology.
    square = [(-1., -1., 0.), (1., -1., 0.), (1., 1., 0.), (-1., 1., 0.)]
    for mode, order in ((5, [0, 1, 3, 2]), (6, [0, 1, 2, 3])):
        positions = [square[i] for i in order]
        vertices = b''.join(struct.pack('<8f', *p, 0., 0., 1.,
                                        (p[0]+1)/2, (p[1]+1)/2) for p in positions)
        faces = [(0, 1, 2), (2, 1, 3)] if mode == 5 else [(0, 1, 2), (0, 2, 3)]
        reference = d/f'reference-{mode}.obj'
        obj = ''.join('v {} {} {}\n'.format(*p) for p in positions)
        obj += ''.join('vt {} {}\n'.format((p[0]+1)/2, (p[1]+1)/2) for p in positions)
        obj += 'vn 0 0 1\n'
        obj += ''.join('f ' + ' '.join(f'{i+1}/{i+1}/1' for i in face) + '\n' for face in faces)
        reference.write_text(obj)
        expected_scene = d/f'reference-{mode}.rt'
        expected_scene.write_text(common+f'material m diffuse .25 .5 .75\nobj m {reference.name}\n')
        def render(scene, name):
            out = d/f'{name}.pfm'
            flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
            result = subprocess.run([renderer, scene, out, '3', '9023', '3', *flags], capture_output=True, text=True)
            assert result.returncode == 0, result.stderr
            return out.read_bytes()
        expected = render(expected_scene, f'reference-{mode}')
        cases = [('implicit', None), ('indexed', [0, 1, 2, 3])]
        if mode == 5:
            # Exact-degenerate connectors cannot change winding of later faces.
            cases.append(('connectors', [0, 1, 2, 2, 2, 1, 3]))
        for label, indices in cases:
            name = f'topology-{mode}-{label}'
            binary = vertices + (struct.pack('<'+'H'*len(indices), *indices) if indices is not None else b'')
            document = make_document(binary)
            document['buffers'][0]['uri'] = name+'.bin'
            document['bufferViews'][0]['byteLength'] = len(vertices)
            for acc in document['accessors'][:3]: acc['count'] = 4
            primitive = document['meshes'][0]['primitives'][0]
            primitive['mode'] = mode
            if indices is None:
                del primitive['indices']
                del document['accessors'][3]
                del document['bufferViews'][1]
            else:
                document['bufferViews'][1].update(byteOffset=len(vertices), byteLength=len(indices)*2)
                document['accessors'][3]['count'] = len(indices)
            document['nodes'] = [{'mesh': 0}]
            document['scenes'] = [{'nodes': [0]}]
            (d/(name+'.bin')).write_bytes(binary)
            (d/(name+'.gltf')).write_text(json.dumps(document))
            run(d/(name+'.gltf'), d/name)
            lines = [line for line in (d/name/'mesh_0.obj').read_text().splitlines() if line.startswith('f ')]
            assert lines == ['f ' + ' '.join(f'{i+1}/{i+1}/{i+1}' for i in face) for face in faces], lines
            scene = d/(name+'.rt')
            scene.write_text(common+f'include {name}/scene.rt\n')
            assert render(scene, name) == expected, f'{name} differs from independent triangles'
        # Invalid topologies and sequences must fail without leaving a directory.
        for label, indices, bad_mode in (('short', [0, 1], mode),
                                         ('degenerate', [0, 0, 0], mode),
                                         ('out-of-range', [0, 1, 9], mode),
                                         ('lines', [0, 1, 2], 1)):
            name = f'topology-{mode}-bad-{label}'
            binary = vertices + struct.pack('<'+'H'*len(indices), *indices)
            document = make_document(binary)
            document['buffers'][0]['uri'] = name+'.bin'
            document['bufferViews'][0]['byteLength'] = len(vertices)
            document['bufferViews'][1].update(byteOffset=len(vertices), byteLength=len(indices)*2)
            for acc in document['accessors'][:3]: acc['count'] = 4
            document['accessors'][3]['count'] = len(indices)
            document['meshes'][0]['primitives'][0]['mode'] = bad_mode
            (d/(name+'.bin')).write_bytes(binary)
            (d/(name+'.gltf')).write_text(json.dumps(document))
            run(d/(name+'.gltf'), d/name, ok=False)
            assert not (d/name).exists()


def main():
    renderer = Path(sys.argv[1]).resolve()
    dxr = '--dxr' in sys.argv[2:]
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        data = make_data()
        doc = make_document(data)
        (d/'mesh.bin').write_bytes(data)
        (d/'external.gltf').write_text(json.dumps(doc))
        embedded = json.loads(json.dumps(doc))
        embedded['buffers'][0]['uri'] = 'data:application/octet-stream;base64,'+base64.b64encode(data).decode()
        (d/'embedded.gltf').write_text(json.dumps(embedded))
        (d/'model.glb').write_bytes(glb(doc, data))
        for source, name in [('external.gltf', 'external'), ('embedded.gltf', 'embedded'), ('model.glb', 'binary')]:
            run(d/source, d/name)
        assert (d/'external/mesh_0.obj').read_bytes() == (d/'binary/mesh_0.obj').read_bytes()
        assert (d/'external/scene.rt').read_bytes() == (d/'embedded/scene.rt').read_bytes()
        obj = (d/'external/mesh_0.obj').read_text()
        assert 'vt 0 0\n' in obj and 'vt 0.5 1\n' in obj and 'vn 0 0 1\n' in obj
        assert 'f 1/1/1 2/2/2 3/3/3' in obj
        assert 'obj gltf_default mesh_0.obj 0.5 0 0 0.25 0 1 0 0 0 0 1 0' in (d/'external/scene.rt').read_text()
        run(d/'external.gltf', d/'prefixed', '--material-prefix', 'chair')
        assert 'material chair_mat_0 diffuse' in (d/'prefixed/scene.rt').read_text()
        assert 'usemtl chair_mat_0' in (d/'prefixed/mesh_0.obj').read_text()
        run(d/'external.gltf', d/'invalid-prefix', '--material-prefix', '../bad', ok=False)
        with_camera = json.loads(json.dumps(doc))
        with_camera['cameras'] = [{'type': 'perspective', 'perspective': {'yfov': .7, 'znear': .1}}]
        with_camera['nodes'].append({'camera': 0, 'translation': [0, 1, 4]})
        with_camera['scenes'][0]['nodes'].append(2)
        (d/'camera.gltf').write_text(json.dumps(with_camera))
        run(d/'camera.gltf', d/'camera-reject', ok=False)
        run(d/'camera.gltf', d/'camera-import', '--ignore-cameras')
        assert (d/'camera-import/scene.rt').read_bytes() == (d/'external/scene.rt').read_bytes()
        multi = json.loads(json.dumps(doc))
        multi['nodes'].append({'mesh': 0})
        multi['scenes'].append({'nodes': [2], 'name': 'alternate'})
        (d/'multi.gltf').write_text(json.dumps(multi))
        run(d/'multi.gltf', d/'second-scene', '--scene', '1')
        run(d/'multi.gltf', d/'named-scene', '--scene-name', 'alternate')
        assert (d/'named-scene/scene.rt').read_bytes() == (d/'second-scene/scene.rt').read_bytes()
        run(d/'multi.gltf', d/'missing-name', '--scene-name', 'missing', ok=False)
        run(d/'multi.gltf', d/'both', '--scene', '1', '--scene-name', 'alternate', ok=False)
        multi['scenes'][0]['name'] = 'alternate'
        (d/'duplicate.gltf').write_text(json.dumps(multi))
        run(d/'duplicate.gltf', d/'duplicate-name', '--scene-name', 'alternate', ok=False)
        run(d/'multi.gltf', d/'bad-scene', '--scene', '2', ok=False)
        before = (d/'external/scene.rt').read_bytes()
        run(d/'external.gltf', d/'external', ok=False)
        assert (d/'external/scene.rt').read_bytes() == before
        for change in ('sparse', 'texture', 'cycle', 'bounds', 'singular', 'overflow', 'vertex-color'):
            invalid = json.loads(json.dumps(doc))
            if change == 'sparse': invalid['accessors'][0]['sparse'] = {'count': 1}
            if change == 'texture': invalid['materials'][0]['pbrMetallicRoughness']['baseColorTexture'] = {'index': 0}
            if change == 'cycle': invalid['nodes'][1]['children'] = [0]
            if change == 'bounds': invalid['bufferViews'][0]['byteLength'] = 2
            if change == 'singular': invalid['nodes'][1]['scale'] = [0, 1, 1]
            if change == 'overflow':
                invalid['nodes'][0]['scale'] = [1e308, 1, 1]
                invalid['nodes'][1]['scale'] = [1e308, 1, 1]
            if change == 'vertex-color': invalid['meshes'][0]['primitives'][0]['attributes']['COLOR_0'] = 0
            bad = d/(change+'.gltf')
            bad.write_text(json.dumps(invalid))
            result = run(bad, d/(change+'_out'), ok=False)
            assert not (d/(change+'_out')).exists(), result.stderr
        # Compare against independently authored world-space geometry.
        (d/'expected.obj').write_text('v -0.25 -1 0\nv 0.75 -1 0\nv 0.25 1 0\nvn 0 0 1\nvt 0 0\nvt 1 0\nvt 0.5 1\nf 1/1/1 2/2/1 3/3/1\n')
        common = 'size 16 16\ncamera 0 0 4 0 0 0 0 1 0 36\nenv 0.6 0.6 0.6\n'
        test_topologies(d, renderer, dxr, common)
        (d/'import.rt').write_text(common+'include external/scene.rt\n')
        (d/'expected.rt').write_text(common+'material m diffuse .25 .5 .75\nobj m expected.obj\n')
        outputs = []
        for name in ('import', 'expected'):
            out = d/(name+'.pfm')
            flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
            proc = subprocess.run([renderer, d/(name+'.rt'), out, '3', '9023', '3', *flags], capture_output=True, text=True)
            assert proc.returncode == 0, proc.stderr
            outputs.append(out.read_bytes())
        assert outputs[0] == outputs[1], 'imported scene differs from world-space reference'
        # An explicit opt-in maps constant fully metallic glTF surfaces to
        # this renderer's tinted GGX model; compare with independent .rt.
        metallic=json.loads(json.dumps(doc))
        metallic['materials'][0]['pbrMetallicRoughness'].update(metallicFactor=1,roughnessFactor=.5)
        (d/'metal.gltf').write_text(json.dumps(metallic))
        run(d/'metal.gltf',d/'metal','--pbr-approx')
        assert 'material gltf_mat_0 ggx 0.25 0.5 0.75 0.25' in (d/'metal/scene.rt').read_text()
        (d/'metal-import.rt').write_text(common+'include metal/scene.rt\n')
        (d/'metal-expected.rt').write_text(common+'material m ggx .25 .5 .75 .25\nobj m expected.obj\n')
        metal_outputs=[]
        for name in ('metal-import','metal-expected'):
            out=d/(name+'.pfm')
            flags=['--no-stats','--compact-mesh'] if dxr else ['--single8']
            proc=subprocess.run([renderer,d/(name+'.rt'),out,'3','9023','3',*flags],capture_output=True,text=True)
            assert proc.returncode==0,proc.stderr
            metal_outputs.append(out.read_bytes())
        assert metal_outputs[0]==metal_outputs[1], 'GGX import differs from independently authored scene'
        # Emission-only approximation is explicitly requested and produces
        # the same light triangles as an independently authored .rt scene.
        emission=json.loads(json.dumps(doc))
        emission['materials'][0]['emissiveFactor']=[.4,.2,.1]
        (d/'emissive.gltf').write_text(json.dumps(emission))
        run(d/'emissive.gltf',d/'emissive-no-opt',ok=False)
        run(d/'emissive.gltf',d/'emissive','--emissive-approx')
        run(d/'emissive.gltf',d/'emissive-both','--emissive-approx','--pbr-approx')
        assert 'material gltf_mat_0 light 0.40000000000000002 0.20000000000000001 0.10000000000000001' in (d/'emissive/scene.rt').read_text()
        assert 'material gltf_mat_0 light 0.40000000000000002 0.20000000000000001 0.10000000000000001' in (d/'emissive-both/scene.rt').read_text()
        (d/'emissive-import.rt').write_text(common+'include emissive/scene.rt\n')
        (d/'emissive-expected.rt').write_text(common+'material m light .4 .2 .1\nobj m expected.obj\n')
        emit_outputs=[]
        for name in ('emissive-import','emissive-expected'):
            out=d/(name+'.pfm')
            flags=['--no-stats','--compact-mesh'] if dxr else ['--single8']
            proc=subprocess.run([renderer,d/(name+'.rt'),out,'3','9023','3',*flags],capture_output=True,text=True)
            assert proc.returncode==0,proc.stderr
            emit_outputs.append(out.read_bytes())
        assert emit_outputs[0]==emit_outputs[1], 'emissive import differs from independent light geometry'
        for label,value in (('emissive-negative',[-1,0,0]),('emissive-range',[2,0,0]),
                            ('emissive-nan',[float('nan'),0,0]),('emissive-short',[1,0]),
                            ('emissive-boolean',[True,0,0])):
            invalid=json.loads(json.dumps(emission))
            invalid['materials'][0]['emissiveFactor']=value
            source=d/(label+'.gltf'); source.write_text(json.dumps(invalid))
            run(source,d/(label+'-out'),'--emissive-approx',ok=False)
            assert not (d/(label+'-out')).exists()
        for label,field,value in (('emissive-double','doubleSided',True),('emissive-texture','emissiveTexture',{'index':0})):
            invalid=json.loads(json.dumps(emission)); invalid['materials'][0][field]=value
            source=d/(label+'.gltf'); source.write_text(json.dumps(invalid))
            run(source,d/(label+'-out'),'--emissive-approx',ok=False)
            assert not (d/(label+'-out')).exists()
        textured_emission=json.loads(json.dumps(emission))
        textured_emission['materials'][0]['pbrMetallicRoughness']['baseColorTexture']={'index':0}
        (d/'emissive-base-texture.gltf').write_text(json.dumps(textured_emission))
        run(d/'emissive-base-texture.gltf',d/'emissive-base-texture','--emissive-approx',ok=False)
        invalid_emission_pbr=json.loads(json.dumps(emission))
        invalid_emission_pbr['materials'][0]['pbrMetallicRoughness']['roughnessFactor']=-1
        (d/'emissive-invalid-pbr.gltf').write_text(json.dumps(invalid_emission_pbr))
        run(d/'emissive-invalid-pbr.gltf',d/'emissive-invalid-pbr','--emissive-approx',ok=False)
        for label,field,value in (('mixed-metal','metallicFactor',.5),('bad-roughness','roughnessFactor',2),
                                  ('nan-metal','metallicFactor',float('nan')),
                                  ('boolean-roughness','roughnessFactor',True)):
            invalid=json.loads(json.dumps(metallic))
            invalid['materials'][0]['pbrMetallicRoughness'][field]=value
            source=d/(label+'.gltf'); source.write_text(json.dumps(invalid))
            run(source,d/(label+'-out'),'--pbr-approx',ok=False)
            assert not (d/(label+'-out')).exists()
        dielectric=json.loads(json.dumps(metallic))
        dielectric['materials'][0]['pbrMetallicRoughness']['metallicFactor']=0
        (d/'dielectric.gltf').write_text(json.dumps(dielectric))
        run(d/'dielectric.gltf',d/'dielectric','--pbr-approx')
        assert 'material gltf_mat_0 diffuse' in (d/'dielectric/scene.rt').read_text()
        sharp=json.loads(json.dumps(metallic))
        sharp['materials'][0]['pbrMetallicRoughness']['roughnessFactor']=0
        (d/'sharp.gltf').write_text(json.dumps(sharp))
        run(d/'sharp.gltf',d/'sharp','--pbr-approx')
        assert 'material gltf_mat_0 ggx 0.25 0.5 0.75 0.125' in (d/'sharp/scene.rt').read_text()
        sharp['materials'][0]['doubleSided']=True
        (d/'double-sided.gltf').write_text(json.dumps(sharp))
        run(d/'double-sided.gltf',d/'double-sided','--pbr-approx',ok=False)
        assert not (d/'double-sided').exists()
        (d/'camera-import.rt').write_text(common+'include camera-import/scene.rt\n')
        camera_output = d/'camera-import.pfm'
        flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
        result = subprocess.run([renderer, d/'camera-import.rt', camera_output, '3', '9023', '3', *flags], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert camera_output.read_bytes() == outputs[0]
        (d/'second.rt').write_text(common+'include second-scene/scene.rt\n')
        (d/'second-expected.obj').write_text('v -1 -1 0\nv 1 -1 0\nv 0 1 0\nf 1 2 3\n')
        (d/'second-expected.rt').write_text(common+'material m diffuse .25 .5 .75\nobj m second-expected.obj\n')
        # Compare selected scene with manually authored identity-transformed geometry.
        second_images = []
        (d/'named.rt').write_text(common+'include named-scene/scene.rt\n')
        for name in ('second', 'second-expected', 'named'):
            out = d/(name+'.pfm')
            result = subprocess.run([renderer, d/(name+'.rt'), out, '3', '9023', '3', *flags], capture_output=True, text=True)
            assert result.returncode == 0, result.stderr
            second_images.append(out.read_bytes())
        assert second_images[0] == second_images[1] == second_images[2]
        # The same textured material is imported from an external image, data URI and GLB bufferView.
        image = Image.new('RGBA', (2, 2))
        image.putdata([(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (255, 255, 255, 255)])
        stream = io.BytesIO()
        image.save(stream, format='PNG')
        png = stream.getvalue()
        (d/'color.png').write_bytes(png)
        textured = json.loads(json.dumps(doc))
        textured['materials'][0]['pbrMetallicRoughness']['baseColorTexture'] = {'index': 0}
        textured['textures'] = [{'source': 0}]
        textured['images'] = [{'uri': 'color.png'}]
        (d/'textured.gltf').write_text(json.dumps(textured))
        run(d/'textured.gltf', d/'textured')
        embedded_image = json.loads(json.dumps(textured))
        embedded_image['images'] = [{'uri': 'data:image/png;base64,'+base64.b64encode(png).decode()}]
        (d/'data-image.gltf').write_text(json.dumps(embedded_image))
        run(d/'data-image.gltf', d/'data-image')
        padded = data + b'\x00'*(-len(data) % 4)
        binary_image = json.loads(json.dumps(textured))
        binary_image['buffers'][0]['byteLength'] = len(padded)+len(png)
        binary_image['bufferViews'].append({'buffer': 0, 'byteOffset': len(padded), 'byteLength': len(png)})
        binary_image['images'] = [{'bufferView': 2, 'mimeType': 'image/png'}]
        (d/'image.glb').write_bytes(glb(binary_image, padded+png))
        run(d/'image.glb', d/'glb-image')
        assert (d/'textured/base_color_0.pfm').read_bytes() == (d/'data-image/base_color_0.pfm').read_bytes() == (d/'glb-image/base_color_0.pfm').read_bytes()
        convert = subprocess.run([sys.executable, CONVERTER.parent/'image_to_pfm.py', d/'color.png', d/'manual.pfm', '--alpha', 'ignore'], capture_output=True, text=True)
        assert convert.returncode == 0, convert.stderr
        assert (d/'manual.pfm').read_bytes() == (d/'textured/base_color_0.pfm').read_bytes()
        (d/'import-texture.rt').write_text(common+'include textured/scene.rt\n')
        (d/'expected-texture.rt').write_text(common+'material m diffuse .25 .5 .75\nalbedo-map m manual.pfm\nobj m expected.obj\n')
        outputs = []
        for name in ('import-texture', 'expected-texture'):
            out = d/(name+'.pfm')
            flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
            proc = subprocess.run([renderer, d/(name+'.rt'), out, '3', '9023', '3', *flags], capture_output=True, text=True)
            assert proc.returncode == 0, proc.stderr
            outputs.append(out.read_bytes())
        assert outputs[0] == outputs[1], 'textured imported scene differs from reference'

        # Required KHR_texture_transform maps directly to the renderer's
        # per-material UV scale and offset, including negative scale and wrap.
        transformed=json.loads(json.dumps(textured))
        transformed['extensionsUsed']=['KHR_texture_transform']
        transformed['extensionsRequired']=['KHR_texture_transform']
        # Extension texCoord takes precedence over the texture-info selection.
        transformed['materials'][0]['pbrMetallicRoughness']['baseColorTexture']['texCoord']=1
        transformed['materials'][0]['pbrMetallicRoughness']['baseColorTexture']['extensions']={
            'KHR_texture_transform':{'scale':[-.5,2], 'offset':[.25,.5], 'rotation':0, 'texCoord':0}}
        (d/'transformed.gltf').write_text(json.dumps(transformed))
        run(d/'transformed.gltf',d/'transformed')
        assert 'uv-transform gltf_mat_0 -0.5 2 0.25 0.5' in (d/'transformed/scene.rt').read_text()
        (d/'transformed-import.rt').write_text(common+'include transformed/scene.rt\n')
        (d/'transformed-expected.rt').write_text(common+'material m diffuse .25 .5 .75\nalbedo-map m manual.pfm\nuv-transform m -.5 2 .25 .5\nobj m expected.obj\n')
        uv_images=[]
        for name in ('transformed-import','transformed-expected'):
            out=d/(name+'.pfm')
            proc=subprocess.run([renderer,d/(name+'.rt'),out,'3','9023','3',*flags],capture_output=True,text=True)
            assert proc.returncode==0,proc.stderr
            uv_images.append(out.read_bytes())
        assert uv_images[0]==uv_images[1], 'transformed texture differs from independent scene'
        assert uv_images[0]!=outputs[0], 'texture transform had no visible effect'

        # Constant metallicFactor=1 can use the same material-specific base
        # color map as diffuse, with the renderer's tinted-GGX approximation.
        metal_tex=json.loads(json.dumps(transformed))
        metal_tex['materials'][0]['pbrMetallicRoughness'].update(metallicFactor=1,roughnessFactor=.5)
        (d/'metal-texture.gltf').write_text(json.dumps(metal_tex))
        run(d/'metal-texture.gltf',d/'metal-texture','--pbr-approx')
        metal_scene=(d/'metal-texture/scene.rt').read_text()
        assert 'material gltf_mat_0 ggx 0.25 0.5 0.75 0.25' in metal_scene
        assert 'albedo-map gltf_mat_0 base_color_0.pfm' in metal_scene
        assert 'uv-transform gltf_mat_0 -0.5 2 0.25 0.5' in metal_scene
        (d/'metal-texture-import.rt').write_text(common+'include metal-texture/scene.rt\n')
        (d/'metal-texture-expected.rt').write_text(common+'material m ggx .25 .5 .75 .25\nalbedo-map m manual.pfm\nuv-transform m -.5 2 .25 .5\nobj m expected.obj\n')
        (d/'metal-no-texture.rt').write_text(common+'material m ggx .25 .5 .75 .25\nobj m expected.obj\n')
        (d/'metal-global-map.rt').write_text(common+'material m ggx .25 .5 .75 .25\nalbedo-map manual.pfm\nobj m expected.obj\n')
        metal_tex_images=[]
        for name in ('metal-texture-import','metal-texture-expected','metal-no-texture','metal-global-map'):
            out=d/(name+'.pfm')
            proc=subprocess.run([renderer,d/(name+'.rt'),out,'64','9023','4',*flags],capture_output=True,text=True)
            assert proc.returncode==0,proc.stderr
            metal_tex_images.append(out.read_bytes())
        assert metal_tex_images[0]==metal_tex_images[1], 'textured GGX import differs from independent scene'
        assert metal_tex_images[0]!=metal_tex_images[2], 'GGX base-color texture had no effect'
        assert metal_tex_images[2]==metal_tex_images[3], 'legacy global albedo map changed GGX'
        (d/'transformed.glb').write_bytes(glb(transformed,data))
        run(d/'transformed.glb',d/'transformed-glb')
        assert (d/'transformed/scene.rt').read_bytes()==(d/'transformed-glb/scene.rt').read_bytes()
        for label,transform in (
            ('rotation',{'rotation':.2}),('nan',{'offset':[float('nan'),0]}),
            ('zero-scale',{'scale':[1,0]}),('bad-vector',{'offset':[1]}),
            ('bad-set',{'texCoord':1}),('bool-set',{'texCoord':False}),
            ('unknown-key',{'mystery':1}),('nonobject',[]),
        ):
            invalid=json.loads(json.dumps(transformed))
            invalid['materials'][0]['pbrMetallicRoughness']['baseColorTexture']['extensions']['KHR_texture_transform']=transform
            name='bad-transform-'+label
            (d/(name+'.gltf')).write_text(json.dumps(invalid))
            run(d/(name+'.gltf'),d/name,ok=False)
            assert not (d/name).exists()
        invalid=json.loads(json.dumps(transformed))
        invalid['extensionsRequired'].append('UNKNOWN_extension')
        (d/'unsupported-required.gltf').write_text(json.dumps(invalid))
        run(d/'unsupported-required.gltf',d/'unsupported-required',ok=False)
        invalid=json.loads(json.dumps(transformed))
        invalid['materials'][0]['pbrMetallicRoughness']['baseColorTexture']['texCoord']=False
        (d/'bad-source-coord.gltf').write_text(json.dumps(invalid))
        run(d/'bad-source-coord.gltf',d/'bad-source-coord',ok=False)


if __name__ == '__main__': main()
