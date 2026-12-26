"""Import a 3MF package and compare CPU/DXR rendering with hand-authored geometry."""
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

TOOL = Path(__file__).resolve().parents[1] / 'tools/three_mf_to_rt.py'
REL = b'''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" Target="/3D/primary.model"/></Relationships>'''
MODEL = '''<model unit="meter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
<resources>
  <object id="1" type="model"><mesh><vertices>
    <vertex x="-1" y="-1" z="0"/><vertex x="1" y="-1" z="0"/><vertex x="0" y="1" z="0"/>
  </vertices><triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh></object>
  <object id="2"><components><component objectid="1" transform="0.5 0 0 0 1 0 0 0 1 0.25 0 0"/></components></object>
</resources><build><item objectid="2" transform="1 0 0 0 1 0 0 0 1 0 0.5 0"/></build></model>'''


def run(*args, ok=True):
    result = subprocess.run([str(x) for x in args], capture_output=True, text=True)
    assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
    return result


def package(path, model, rel=REL):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('_rels/.rels', rel)
        z.writestr('3D/primary.model', model)
        # A conventional filename must not supersede the package relationship.
        z.writestr('3D/3dmodel.model', '<invalid/>')


def main():
    renderer = Path(sys.argv[1]).resolve()
    dxr = '--dxr' in sys.argv[2:]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root/'model.3mf'
        package(source, MODEL)
        run(sys.executable, TOOL, source, root/'imported')
        scene = (root/'imported/scene.rt').read_text()
        assert 'obj mf3_default mesh_1.obj 0.5 0 0 0.25 0 1 0 0.5 0 0 1 0' in scene
        (root/'manual.obj').write_text('v -0.25 -0.5 0\nv 0.75 -0.5 0\nv 0.25 1.5 0\nf 1 2 3\n')
        common = 'size 24 24\ncamera 0 0.5 4 0 0.5 0 0 1 0 36\nenv .6 .6 .6\n'
        (root/'import.rt').write_text(common+'include imported/scene.rt\n')
        (root/'manual.rt').write_text(common+'material m diffuse .8 .8 .8\nobj m manual.obj\n')
        outputs = []
        for name in ('import', 'manual'):
            image = root/(name+'.pfm')
            flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
            run(renderer, root/(name+'.rt'), image, 3, 42, 3, *flags)
            outputs.append(image.read_bytes())
        assert outputs[0] == outputs[1]
        # Base display colors are sRGB; object defaults and triangle overrides use separate materials.
        colored_model = '''<model unit="meter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
<resources><basematerials id="4"><base name="red" displaycolor="#FF0000"/><base name="green" displaycolor="#00FF00FF"/><base name="mid" displaycolor="#804000"/></basematerials>
<object id="1" pid="004" pindex="0"><mesh><vertices>
<vertex x="-1" y="-1" z="0"/><vertex x="0" y="-1" z="0"/><vertex x="-0.5" y="1" z="0"/>
<vertex x="0" y="-1" z="0"/><vertex x="1" y="-1" z="0"/><vertex x="0.5" y="1" z="0"/>
</vertices><triangles><triangle v1="0" v2="1" v3="2"/><triangle v1="3" v2="4" v3="5" p1="1" p2="1" p3="1"/></triangles></mesh></object>
</resources><build><item objectid="001"/></build></model>'''
        # A triangle pid without p1 retains the object's default property.
        inherited = colored_model.replace('</basematerials>\n<object', '</basematerials><basematerials id="5"><base name="blue" displaycolor="#0000FF"/></basematerials>\n<object')
        inherited = inherited.replace('p1="1" p2="1" p3="1"', 'pid="5"')
        package(root/'inherited.3mf', inherited)
        run(sys.executable, TOOL, root/'inherited.3mf', root/'inherited')
        inherited_mesh = (root/'inherited/mesh_1.obj').read_text()
        assert inherited_mesh.count('usemtl mf3_mat_4_0') == 1
        assert 'usemtl mf3_mat_5_0' not in inherited_mesh
        package(root/'colored.3mf', colored_model)
        run(sys.executable, TOOL, root/'colored.3mf', root/'colored')
        text = (root/'colored/scene.rt').read_text()
        assert 'material mf3_mat_4_0 diffuse 1 0 0' in text
        assert 'material mf3_mat_4_1 diffuse 0 1 0' in text
        midpoint = next(line for line in text.splitlines() if line.startswith('material mf3_mat_4_2 ')).split()
        assert abs(float(midpoint[3]) - 0.21586050011389926) < 1e-14
        assert abs(float(midpoint[4]) - 0.05126945837404324) < 1e-14
        mesh = (root/'colored/mesh_1.obj').read_text()
        assert 'usemtl mf3_mat_4_0' in mesh and 'usemtl mf3_mat_4_1' in mesh
        (root/'colored-manual.obj').write_text('v -1 -1 0\nv 0 -1 0\nv -.5 1 0\nv 0 -1 0\nv 1 -1 0\nv .5 1 0\nusemtl red\nf 1 2 3\nusemtl green\nf 4 5 6\n')
        (root/'colored-import.rt').write_text(common+'include colored/scene.rt\n')
        (root/'colored-manual.rt').write_text(common+'material red diffuse 1 0 0\nmaterial green diffuse 0 1 0\nobj red colored-manual.obj\n')
        outputs = []
        for name in ('colored-import', 'colored-manual'):
            image = root/(name+'.pfm')
            flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
            run(renderer, root/(name+'.rt'), image, 3, 42, 3, *flags)
            outputs.append(image.read_bytes())
        assert outputs[0] == outputs[1]
        for name, bad in (
            ('alpha-material', colored_model.replace('#FF0000', '#FF000080', 1)),
            ('gradient-material', colored_model.replace('p1="1" p2="1"', 'p1="1" p2="0"')),
            ('missing-material', colored_model.replace('pid="004"', 'pid="009"')),
            ('bad-material-index', colored_model.replace('pindex="0"', 'pindex="3"')),
        ):
            package(root/(name+'.3mf'), bad)
            run(sys.executable, TOOL, root/(name+'.3mf'), root/name, ok=False)
            assert not (root/name).exists()
        before = (root/'imported/scene.rt').read_bytes()
        run(sys.executable, TOOL, source, root/'imported', ok=False)
        assert (root/'imported/scene.rt').read_bytes() == before
        for name, bad in (
            ('cycle', MODEL.replace('<component objectid="1"', '<component objectid="2"')),
            ('missing', MODEL.replace('<component objectid="1"', '<component objectid="9"')),
            ('invalid-index', MODEL.replace('v3="2"', 'v3="3"')),
            ('material', MODEL.replace('v3="2"', 'v3="2" pid="3"')),
            ('singular', MODEL.replace('0.5 0 0 0 1', '0 0 0 0 1')),
            ('doctype', '<!DOCTYPE model [<!ENTITY a "x">]>'+MODEL),
        ):
            badfile = root/(name+'.3mf')
            package(badfile, bad)
            run(sys.executable, TOOL, badfile, root/name, ok=False)
            assert not (root/name).exists()
        external = root/'external.3mf'
        package(external, MODEL, REL.replace(b'Target="/3D/primary.model"', b'Target="https://example.org/m.model" TargetMode="External"'))
        run(sys.executable, TOOL, external, root/'external', ok=False)


if __name__ == '__main__': main()
